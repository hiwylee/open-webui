## Oracle metadata in the experimental metadata_oracle branch

This section applies to the Oracle fork of Open WebUI 0.14.1. The standard development image may lack these changes. Use a standard backend with python-oracledb and SQLAlchemy asyncio installed. The slim build rejects Oracle metadata connections.

The metadata database holds logins, settings, chats and messages. The vector backend stores searchable chunks. Setting only `VECTOR_DB=oracle23ai` leaves metadata on the default database. To test both on an isolated Autonomous Database schema, supply these environment variables at runtime.

```dotenv
DATABASE_TYPE=oracle+oracledb
DATABASE_URL=oracle+oracledb://
ORACLE_DB_USE_WALLET=true
ORACLE_DB_USER=<dedicated_development_user>
ORACLE_DB_PASSWORD=<secret>
ORACLE_DB_DSN=<tns_alias>
ORACLE_WALLET_DIR=/wallet
ORACLE_WALLET_PASSWORD=<wallet_secret>
ENABLE_DB_MIGRATIONS=true
VECTOR_DB=oracle23ai
ORACLE_VECTOR_LENGTH=384
EMBEDDING_ENGINE=
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
```

Leave `DATABASE_MIGRATION_URL` unset in Wallet mode. A separate target would conflict with the Wallet credentials and DSN, so the migration engine rejects it.

Mount the Wallet read-only at the path seen by the container. Leave `DATABASE_USER` and `DATABASE_PASSWORD` unset when using the same credentials for both backends. For a separate metadata account set both values. Partial pairs are rejected. Both clients share the Wallet and DSN. Keep secrets outside source control and images. Never run the service as ADMIN.

### Schema setup and compatibility

Set `ENABLE_DB_MIGRATIONS=true` for a dedicated Oracle owner. The service uses its own Alembic graph in `migrations_oracle`, with 60 tables at `owui_0001` and 87 explicit indexes at `owui_0002`. Revision `owui_0003` widens `notification.event_key` to VARCHAR2(512 CHAR) and preserves existing keys. Revision `owui_0004` adds the nullable `group_member.oauth_provider` column. Revision `owui_0005` stores additional OAuth grants in `group_member.extra_oauth_providers`. Allow two concurrent connections, CREATE SESSION, CREATE TABLE, enough tablespace quota and permission to create indexes on the schema's tables. A separate guard session holds the migration lock across implicit DDL commits. The owner must match `DATABASE_SCHEMA` if configured. For a separate runtime user, run the upgrade as the owner before deployment, then disable startup migrations for the runtime account.

From the backend directory with the same runtime environment:

```sh
python -m alembic -c open_webui/alembic-oracle.ini current
python -m alembic -c open_webui/alembic-oracle.ini upgrade head
```

Back up existing schemas before adoption. The verifier compares model tables, columns, keys and indexes against the Oracle catalog. Compatible unversioned tables are retained. Missing ordinary indexes can be created during adoption. Conflicting definitions, missing tables, legacy migration records and unknown revisions require manual review. A failed operation can leave the lock table or partially committed DDL. Do not stamp the database or remove existing objects to suppress errors.

If the initial table creation stops before `owui_0001` is recorded, stop all startup workers. Capture the Oracle error, back up the partial schema and compare the catalog with the frozen DDL in `migrations_oracle/versions/owui_0001_tables.py`. Resolve the original cause. Restore a verified backup or have the owner reconcile only confirmed missing objects in dependency order. Run `upgrade head` and then `current` before restarting. The automatic adoption check deliberately stops on missing tables. It allows extra nullable or defaulted columns. Review additional CHECK constraints and unique indexes separately because they can still reject application writes.

The fork configures both the synchronous startup engine and asynchronous request engine. Oracle-specific mappings handle quoted names, bounded key columns, CLOB-backed JSON, JSON path access and Boolean predicates. Config writes use MERGE. Group and team queries use recursive UNION ALL with cycle detection and deduplication. Group and team hierarchy changes use an exclusive table lock with a 15-second wait. Verify these operations as the runtime account before enabling cross-schema writes. Avoid granting broad system privileges to resolve a lock failure.

Oracle checks the JSON type of the internal chat flag. Store a Boolean. The string "true" does not count as true on Oracle or SQLite and may be coerced to true on PostgreSQL. Knowledge searches extract the body as a CLOB before applying the search window.

Oracle compares webhook tokens in full. Chat titles, note titles and knowledge filenames sort by the first 1,000 characters, with ID as the tie breaker. Config repair retains conflicting legacy rows for review. Task title and due date sorts also use bounded text keys.

### OAuth and webhook deployment

Stop old workers before upgrading. SQLite and PostgreSQL apply `b2f9a8126d37` and `f83db73206ad` after `7d2f4b9c1e60`. Oracle applies `owui_0004` and `owui_0005`. Each direct membership may have a manual grant and multiple OAuth providers. Removing a provider only removes access when no other grant remains. Unreadable claims prevent browser login and token exchange when the provider has unblocked grants to verify. An explicit empty array revokes that provider’s unblocked grants.

Pre-upgrade memberships have no reliable source. A subsequent login cannot prove that a local grant should be discarded. Before rollout, back up the schema and reconcile these rows against administrator records and IdP assignments. Run from the repository root with `PYTHONPATH=backend` and the intended runtime database settings. Keep the CSV files private.

1. Run `python scripts/reconcile_oauth_memberships.py > inventory.csv`. Review the membership, group and user IDs. Remove obsolete access through administration. Keep manual grants and uncertain rows out of the import.
2. Create `reviewed.csv` with the same header. Include only confirmed OAuth-only memberships and fill `provider` with the exact configured provider key. The import retains any additional provider grants already recorded.
3. Run `python scripts/reconcile_oauth_memberships.py --reviewed reviewed.csv` to validate. Add `--apply` to commit in one transaction. A stale ID, changed owner or duplicate aborts the batch. The tool assigns provenance only. It does not contact an IdP or revoke an existing session.
4. Verify removal on a test account by signing in with an explicit empty group list. Check other-provider and manual access separately. A remaining unattributed row continues to grant access until reviewed.

Reconnect MCP OAuth clients after upgrade. Legacy tokens lack a destination binding. Connector URL or registration changes invalidate existing grants for use by that connector. A changed token endpoint also blocks refresh. Disabled or inaccessible connections cannot start authorization.

Webhook paths are excluded from FastAPI tracing and masked in application access and audit logs. Configure equivalent redaction on proxies and external monitoring systems. Rotate tokens that may have appeared in historical logs or traces.

### Regression tests

Run from the repository root with the standard backend dependencies, a test `WEBUI_SECRET_KEY` and `PYTHONPATH=backend`. The first command uses temporary SQLite storage and mocked external requests. The last two commands write permanent fixtures and require a disposable, initially empty local Oracle Free owner named `OWUI_TEST_*`. Set `DATABASE_URL` to its `oracle+oracledb` URL at `127.0.0.1:1521/?service_name=FREEPDB1` and disable Wallet mode.

```sh
python scripts/test_plugin_failures.py
python scripts/test_oracle_migrations.py
python scripts/test_oracle_metadata.py
```

### SQLite rehearsal

Stop writes, create a consistent SQLite backup and verify its integrity. Inventory all tables. Migrate related rows together, including `chat_message` for message bodies. Keep the SQLite Alembic revision separate. Compare counts and normalized row hashes before committing. Test password sign-in, chat retrieval and a restart. File storage, indexes and external models need independent verification. Do not infer production migration coverage from an empty table or a small fixture.

### Source map

All paths are relative to `backend/open_webui/`.

| Module | Oracle behavior to verify |
| --- | --- |
| `internal/db.py` | Applies Wallet arguments to both sync and async engines. Registers metadata hooks. The recursive query helper uses CYCLE and DISTINCT on Oracle. |
| `internal/oracle_compatibility.py` | Validates Wallet settings. Handles reserved table names, constrained key widths, duplicate indexes, JSON null and path reads, and Boolean comparisons. |
| `models/config.py` | Formats the MERGE target from the mapped table and its schema. In a concurrent primary-key race, seeding preserves the committed value and explicit upsert applies the requested value. Other keys in the batch must survive. |
| `models/groups.py` | Uses the recursive helper for ancestors, descendants and inherited user memberships. |
| `models/teams.py` | Uses the same helper for parent and child teams. |

For a separate schema owner, set `DATABASE_SCHEMA` to the exact owner name. Grant the application account only the necessary object privileges. Test with a same-named config table in the login schema and verify that it is unchanged. This setting applies to ORM metadata. The vector client's raw SQL uses the connected account's current schema.

### Compatibility boundary

The original 90 migrations are still used by SQLite and PostgreSQL. The Oracle baseline represents upstream revision `7d2f4b9c1e60`. It does not convert arbitrary historical databases. On upstream updates, review any new data conversions, add corresponding Oracle revisions and update the compatibility guard only after testing. Offline SQL generation, stamping and automatic downgrade are unsupported.
