"""Database-backed configuration with per-key storage.

Replaces the old single-row JSON blob machinery with a simple per-key model
mirroring cptr's Config.

Each config key is stored as its own row: key TEXT PK, value JSON.
Reads are direct DB lookups. Writes are explicit awaited upserts that raise on
failure (no more fire-and-forget create_task).
"""

from __future__ import annotations

import logging
import time
from copy import deepcopy
from typing import Any, ClassVar

from fastapi.encoders import jsonable_encoder
from open_webui.internal.db import Base, get_async_db, get_async_db_context
from sqlalchemy import JSON, BigInteger, Column, Text, bindparam, delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

API_CONFIG_KEYS = ('openai.api_configs', 'ollama.api_configs')
DICT_CONFIG_KEY_ALIASES = {
    'openai.api_configs': ('OPENAI_API_CONFIGS',),
    'ollama.api_configs': ('OLLAMA_API_CONFIGS',),
    'rag.mineru_params': ('MINERU_PARAMS',),
    'rag.docling_params': ('DOCLING_PARAMS',),
    'rag.mistral_ocr_params': ('MISTRAL_OCR_PARAMS',),
    'web.search.linkup_search_params': ('LINKUP_SEARCH_PARAMS',),
    'image_generation.automatic1111.api_params': ('AUTOMATIC1111_PARAMS',),
    'image_generation.openai.params': ('IMAGES_OPENAI_API_PARAMS',),
    'audio.tts.openai.params': ('AUDIO_TTS_OPENAI_PARAMS',),
    'audio.realtime.input_params': ('AUDIO_REALTIME_INPUT_PARAMS',),
    'models.default_metadata': ('DEFAULT_MODEL_METADATA',),
    'models.default_params': ('DEFAULT_MODEL_PARAMS',),
    'system_model.params': ('TASK_MODEL_PARAMS',),
    'ui.default_interface_settings': ('DEFAULT_INTERFACE_SETTINGS',),
    'user.permissions': ('USER_PERMISSIONS',),
}
DICT_CONFIG_KEYS = tuple(DICT_CONFIG_KEY_ALIASES)
API_CONFIG_FIELDS = (
    'enable',
    'key',
    'prefix_id',
    'tags',
    'model_ids',
    'connection_type',
    'provider',
    'auth_type',
    'headers',
    'azure',
    'api_type',
    'api_version',
    'extra_params',
    'passthrough_params',
)


def _split_api_config_fragment(fragment: str, known_keys=()) -> tuple[str, list[str]] | None:
    if not fragment:
        return None

    first, _, rest = fragment.partition('.')
    if first.isdigit() and rest:
        return first, rest.split('.')

    # A URL or a nested header name can itself contain a field name.
    candidates = []
    for index, char in enumerate(fragment):
        if char != '.' or not index:
            continue
        path = fragment[index + 1:].split('.')
        if path[0] in API_CONFIG_FIELDS and all(path):
            candidates.append((fragment[:index], path))
    known = [candidate for candidate in candidates if candidate[0] in known_keys]
    if known:
        return known[0] if len(known) == 1 else None
    # Without a known connector, keep ambiguous rows for manual repair.
    return candidates[0] if len(candidates) == 1 else None


def _same_json(left: Any, right: Any) -> bool:
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same_json(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_same_json(a, b) for a, b in zip(left, right))
    return left == right


def _assign_path(target: dict, path: list[str], value: Any) -> bool:
    current = target
    for part in path[:-1]:
        current = current.setdefault(part, {})
        if not isinstance(current, dict):
            return False
    if path[-1] in current and not _same_json(current[path[-1]], value):
        return False
    current[path[-1]] = value
    return True


def _json_value(value: Any) -> Any:
    return jsonable_encoder(value)


async def _oracle_merge_config(db, rows, *, overwrite=False):
    if not rows:
        return
    table = Config.__table__
    target = db.get_bind(mapper=Config).dialect.identifier_preparer.format_table(table)
    update = 'WHEN MATCHED THEN UPDATE SET t.value = :value_, t.updated_at = :ts' if overwrite else ''
    # Under READ COMMITTED another session may commit this key after MERGE
    # chose the insert branch. Resolve only a collision on the requested key.
    collision = (
        f'UPDATE {target} SET value = :value_, updated_at = :ts WHERE key = :k; '
        'IF SQL%ROWCOUNT = 0 THEN RAISE; END IF;'
        if overwrite
        else f'SELECT COUNT(*) INTO found_key FROM {target} WHERE key = :k; '
        'IF found_key = 0 THEN RAISE; END IF;'
    )
    statement = text(
        'DECLARE found_key NUMBER; BEGIN '
        f'MERGE INTO {target} t USING (SELECT :k AS k FROM dual) s ON (t.key = s.k) '
        f'{update} '
        'WHEN NOT MATCHED THEN INSERT (key, value, updated_at) VALUES (s.k, :value_, :ts); '
        f'EXCEPTION WHEN DUP_VAL_ON_INDEX THEN {collision} END;'
    ).bindparams(bindparam('value_', type_=table.c.value.type))
    # Acquire keys in a stable order when multiple workers seed the same defaults.
    params = [dict(k=row['key'], value_=row['value'], ts=row['updated_at']) for row in rows]
    await db.execute(statement, sorted(params, key=lambda row: row['k']))



# Model


class Config(Base):
    """Per-key config storage. Each row is one config key."""

    __tablename__ = 'config'

    key = Column(Text, primary_key=True)
    value = Column(JSON, nullable=False)
    updated_at = Column(BigInteger, nullable=True)

    DEFAULTS: ClassVar[dict[str, Any]] = {}
    PERSISTENT_ENABLED: ClassVar[bool] = True
    OAUTH_PERSISTENT_ENABLED: ClassVar[bool] = False

    # Class methods

    @classmethod
    def configure(
        cls,
        *,
        defaults: dict[str, Any] | None = None,
        enable_persistent: bool = True,
        enable_oauth_persistent: bool = False,
    ) -> None:
        cls.DEFAULTS = dict(defaults or {})
        cls.PERSISTENT_ENABLED = enable_persistent
        cls.OAUTH_PERSISTENT_ENABLED = enable_oauth_persistent

    @classmethod
    def default_value(cls, key: str, default: Any = None) -> Any:
        return cls.DEFAULTS.get(key, default)

    @classmethod
    def persistent_enabled_for(cls, key: str) -> bool:
        if not cls.PERSISTENT_ENABLED:
            return False
        if key.startswith('oauth.') and not cls.OAUTH_PERSISTENT_ENABLED:
            return False
        return True

    @staticmethod
    async def get(key: str, default: Any = None, *, db: AsyncSession | None = None) -> Any:
        """Get a config value by key. Returns default if not set."""
        if not Config.persistent_enabled_for(key):
            return Config.default_value(key, default)
        async with get_async_db_context(db) as db:
            row = await db.get(Config, key)
            return row.value if row else Config.default_value(key, default)

    @staticmethod
    async def get_many(*keys: str, db: AsyncSession | None = None) -> dict:
        """Get multiple config values. Returns {key: value} for keys that exist."""
        disabled_values = {
            key: Config.default_value(key)
            for key in keys
            if not Config.persistent_enabled_for(key) and key in Config.DEFAULTS
        }
        enabled_keys = {key for key in keys if Config.persistent_enabled_for(key)}
        if not enabled_keys:
            return disabled_values
        async with get_async_db_context(db) as db:
            result = await db.execute(select(Config).where(Config.key.in_(enabled_keys)))
            values = {row.key: row.value for row in result.scalars().all()}
            return {
                key: values.get(key, Config.default_value(key))
                for key in keys
                if key in values or key in Config.DEFAULTS or key in disabled_values
            }

    @staticmethod
    async def get_namespace(namespace: str) -> dict:
        """Get all config keys under a dotted namespace."""
        default_values = {
            key: value
            for key, value in Config.DEFAULTS.items()
            if key.startswith(f'{namespace}.') and not Config.persistent_enabled_for(key)
        }
        if not Config.PERSISTENT_ENABLED:
            return default_values
        async with get_async_db() as db:
            result = await db.execute(select(Config).where(Config.key.like(f'{namespace}.%')))
            values = {row.key: row.value for row in result.scalars().all()}
            values.update(default_values)
            return values

    @staticmethod
    async def get_all() -> dict:
        """Get all config as {key: value}."""
        if not Config.PERSISTENT_ENABLED:
            return dict(Config.DEFAULTS)
        async with get_async_db() as db:
            result = await db.execute(select(Config))
            values = {row.key: row.value for row in result.scalars().all()}
            if not Config.OAUTH_PERSISTENT_ENABLED:
                values.update({key: value for key, value in Config.DEFAULTS.items() if key.startswith('oauth.')})
            return values

    @staticmethod
    async def upsert(updates: dict, *, db: AsyncSession | None = None) -> None:
        """Upsert multiple config key-value pairs. Raises on failure."""
        persistent_updates = {}
        for key, value in updates.items():
            value = _json_value(value)
            if Config.persistent_enabled_for(key):
                persistent_updates[key] = value
            else:
                Config.DEFAULTS[key] = value

        if not persistent_updates:
            return

        if db is None:
            async with get_async_db() as session:
                await Config.upsert(persistent_updates, db=session)
                await session.commit()
            return

        now = int(time.time())
        insert = sqlite_insert if db.bind.dialect.name == 'sqlite' else pg_insert
        for key, value in persistent_updates.items():
            existing = await db.get(Config, key)
            if existing:
                existing.value = value
                existing.updated_at = now
            elif db.bind.dialect.name == 'oracle':
                await _oracle_merge_config(db, [dict(key=key, value=value, updated_at=now)], overwrite=True)
            else:
                await db.execute(
                    insert(Config)
                    .values(key=key, value=value, updated_at=now)
                    .on_conflict_do_update(index_elements=['key'], set_=dict(value=value, updated_at=now))
                )
        await db.flush()

    @staticmethod
    async def replace_if_unchanged(key: str, expected: Any, value: Any) -> bool:
        """Reject stale snapshots after external requests, including list reorders."""
        if not Config.persistent_enabled_for(key):
            if not _same_json(Config.default_value(key), expected):
                return False
            Config.DEFAULTS[key] = _json_value(value)
            return True
        async with get_async_db() as db:
            if db.bind.dialect.name == 'sqlite':
                await db.execute(text('BEGIN IMMEDIATE'))
            row = await db.get(Config, key, with_for_update=True)
            if row is None or not _same_json(row.value, expected):
                return False
            row.value = _json_value(value)
            row.updated_at = int(time.time())
            await db.commit()
            return True

    @staticmethod
    async def delete(key: str) -> bool:
        """Delete a config key. Returns True if it existed."""
        async with get_async_db() as db:
            row = await db.get(Config, key)
            if row:
                await db.delete(row)
                await db.commit()
                return True
            return False

    @staticmethod
    async def clear() -> None:
        """Delete all config rows."""
        async with get_async_db() as db:
            await db.execute(delete(Config))
            await db.commit()

    @staticmethod
    async def seed_defaults(defaults: dict) -> None:
        """Insert keys that don't yet exist in the DB.

        Called at startup to ensure all known config keys have values.
        Existing DB values take precedence over defaults.
        """
        async with get_async_db() as db:
            result = await db.execute(select(Config.key))
            existing_keys = {row[0] for row in result.all()}

            now = int(time.time())
            new_rows = []
            for key, value in defaults.items():
                # Skip keys the DB is not authoritative for (e.g. oauth.* while
                # ENABLE_OAUTH_PERSISTENT_CONFIG is off), matching the read paths.
                if not Config.persistent_enabled_for(key):
                    continue
                if key not in existing_keys:
                    new_rows.append(dict(key=key, value=_json_value(value), updated_at=now))

            if new_rows:
                insert = sqlite_insert if db.bind.dialect.name == 'sqlite' else pg_insert
                # Another instance starting at the same time may have seeded the same keys
                if db.bind.dialect.name == 'oracle':
                    await _oracle_merge_config(db, new_rows)
                else:
                    await db.execute(insert(Config).on_conflict_do_nothing(index_elements=['key']), new_rows)
                await db.commit()
                log.info('Seeded %d new config defaults', len(new_rows))

    @staticmethod
    async def rename_prefix(old_prefix: str, new_prefix: str) -> None:
        """Move persisted config keys from one dotted prefix to another."""
        if not Config.PERSISTENT_ENABLED:
            return

        async with get_async_db() as db:
            prefix = old_prefix + '.'
            result = await db.execute(
                select(Config).where(Config.key.startswith(prefix, autoescape=True)).with_for_update()
            )
            now = int(time.time())
            moved_count = 0
            for row in result.scalars():
                # SQLite LIKE can also return different-case matches.
                if not row.key.startswith(prefix):
                    continue
                new_key = new_prefix + '.' + row.key[len(prefix):]
                if await db.get(Config, new_key) is not None:
                    continue
                # A concurrent target insert must roll back the move.
                row.key = new_key
                row.updated_at = now
                moved_count += 1

            await db.commit()
            log.info('Renamed %d config keys from %s.* to %s.*', moved_count, old_prefix, new_prefix)

    @staticmethod
    async def repair_config_rows() -> None:
        """Repair known legacy config row shapes."""
        if not Config.PERSISTENT_ENABLED:
            return

        async with get_async_db() as db:
            repaired_keys: list[str] = []
            orphan_keys: list[str] = []
            default_model_keys: list[str] = []
            now = int(time.time())
            for config_key, aliases in DICT_CONFIG_KEY_ALIASES.items():
                prefixes = (config_key, *aliases)
                rows = []
                for key_prefix in prefixes:
                    result = await db.execute(
                        select(Config).where(Config.key.startswith(key_prefix + '.', autoescape=True)).with_for_update()
                    )
                    rows.extend(result.scalars().all())
                if not rows:
                    continue

                existing = await db.get(Config, config_key, with_for_update=True)
                if existing and not isinstance(existing.value, dict):
                    continue
                repaired = deepcopy(existing.value) if existing else {}

                known_keys = set(repaired)
                if config_key in API_CONFIG_KEYS:
                    urls_key = 'openai.api_base_urls' if config_key == 'openai.api_configs' else 'ollama.base_urls'
                    urls = await db.get(Config, urls_key)
                    if urls and isinstance(urls.value, list):
                        known_keys.update(url for url in urls.value if isinstance(url, str))
                repaired_any = False
                for row in rows:
                    fragment = None
                    for key_prefix in prefixes:
                        prefix = f'{key_prefix}.'
                        if row.key.startswith(prefix):
                            fragment = row.key.removeprefix(prefix)
                            break
                    if fragment is None:
                        continue

                    if config_key in API_CONFIG_KEYS:
                        split = _split_api_config_fragment(fragment, known_keys)
                        if not split:
                            continue
                        object_key, field_path = split
                    else:
                        object_key, field_path = None, fragment.split('.')

                    target = repaired
                    if object_key is not None:
                        target = repaired.setdefault(object_key, {})
                        if not isinstance(target, dict):
                            continue

                    if not _assign_path(target, field_path, row.value):
                        continue
                    orphan_keys.append(row.key)
                    repaired_any = True

                if not repaired_any:
                    continue

                if existing:
                    existing.value = repaired
                    existing.updated_at = now
                else:
                    # Fail atomically if another writer created the parent.
                    db.add(Config(key=config_key, value=repaired, updated_at=now))
                repaired_keys.append(config_key)

            if orphan_keys:
                await db.execute(delete(Config).where(Config.key.in_(orphan_keys)))

            for key in ('ui.default_models', 'ui.default_pinned_models'):
                row = await db.get(Config, key)
                if not row or not isinstance(row.value, list):
                    continue

                row.value = ','.join(model_id for model_id in (str(item).strip() for item in row.value) if model_id)
                row.updated_at = now
                default_model_keys.append(key)

            if repaired_keys or orphan_keys or default_model_keys:
                await db.commit()
                if repaired_keys or orphan_keys:
                    log.info('Repaired flattened dict config rows for %s', ', '.join(repaired_keys))
                if default_model_keys:
                    log.info('Repaired default model config rows for %s', ', '.join(default_model_keys))
