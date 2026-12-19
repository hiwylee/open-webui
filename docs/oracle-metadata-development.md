## Oracle metadata in the experimental metadata_oracle branch

This section applies to the Oracle fork of Open WebUI 0.14.1. The standard development image may lack these changes. Use a standard backend with python-oracledb and SQLAlchemy asyncio installed. The slim build rejects Oracle metadata connections. Oracle Database 23ai or later is required because the baseline DDL uses boolean expressions. Migrations stop with a clear error on 19c and 21c.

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

Leave `DATABASE_MIGRATION_URL` unset in Wallet mode. A separate target would conflict with the Wallet credentials and DSN, so the migration engine rejects it. Wallet mode also refuses to start when `DATABASE_URL` or `DATABASE_HOST` names a database, because it would ignore that setting and use the vector store's account.

For a direct Oracle connection, provide an Oracle `DATABASE_URL` or set `DATABASE_TYPE=oracle` with `DATABASE_USER`, `DATABASE_PASSWORD`, `DATABASE_HOST`, `DATABASE_PORT`, and `DATABASE_NAME`. For the separate variables, `DATABASE_NAME` is the Oracle service name. An incomplete Oracle configuration stops startup.

Mount the Wallet read-only at the path seen by the container. Give metadata its own owner: set `DATABASE_USER` and `DATABASE_PASSWORD` to an account other than `ORACLE_DB_USER`, so privileges, backups and the vector table stay apart. Partial pairs are rejected. `ORACLE_METADATA_SHARE_VECTOR_ACCOUNT` decides whether metadata may use the vector store account instead: `true` allows it, `false` refuses to start, and unset allows it with a startup warning. A later release will require one of the two. To split an existing shared schema, keep the metadata tables in place and move only `document_chunk` to a new vector owner, then point `ORACLE_DB_USER` at that owner. Both clients share the Wallet and DSN. Keep secrets outside source control and images. Never run the service as ADMIN.

### Schema setup and compatibility

Set `ENABLE_DB_MIGRATIONS=true` for a dedicated Oracle owner. The service uses its own Alembic graph in `migrations_oracle`, with 60 tables at `owui_0001` and 87 explicit indexes at `owui_0002`. Revision `owui_0003` widens `notification.event_key` to VARCHAR2(512 CHAR) and preserves existing keys. Revision `owui_0004` adds the nullable `group_member.oauth_provider` column. Revision `owui_0005` stores additional OAuth grants in `group_member.extra_oauth_providers`. Revision `owui_0006` aligns NULL handling with the other databases. It lets empty titles, names and text be saved, allows more than one person per channel, and enforces unique email addresses regardless of letter case. It stops if two accounts already differ only in letter case. Merge them first. Allow two concurrent connections, CREATE SESSION, CREATE TABLE, enough tablespace quota and permission to create indexes on the schema's tables. A separate guard session holds the migration lock across implicit DDL commits. The owner must match `DATABASE_SCHEMA` if configured. For a separate runtime user, run the upgrade as the owner before deployment, then disable startup migrations for the runtime account.

From the backend directory with the same runtime environment:

```sh
python -m alembic -c open_webui/alembic-oracle.ini current
python -m alembic -c open_webui/alembic-oracle.ini upgrade head
```

Back up existing schemas before adoption. The verifier compares model tables, columns, keys and indexes against the Oracle catalog. Compatible unversioned tables are retained. Missing ordinary indexes can be created during adoption. Conflicting definitions, missing tables, legacy migration records and unknown revisions require manual review. A failed operation can leave the lock table or partially committed DDL. Do not stamp the database or remove existing objects to suppress errors.

If the initial table creation is interrupted, restart the service. It resumes only when the version table is empty and the existing tables are an unchanged, empty prefix of the frozen DDL, created after the version table. In every other case it stops without changing anything. Then stop all startup workers. Capture the Oracle error, back up the partial schema and compare the catalog with the frozen DDL in `migrations_oracle/versions/owui_0001_tables.py`. Resolve the original cause. Restore a verified backup or have the owner reconcile only confirmed missing objects in dependency order. Run `upgrade head` and then `current` before restarting. The adoption check for other schemas deliberately stops on missing tables. When `DATABASE_MIGRATION_URL` differs from `DATABASE_URL`, startup compares both database and PDB identities. If the connections use different default schemas in the same PDB, set `DATABASE_SCHEMA` to the migration owner so the application addresses the same tables. The adoption check allows extra nullable or defaulted columns. Review additional CHECK constraints and unique indexes separately because they can still reject application writes.

The fork configures both the synchronous startup engine and asynchronous request engine. Oracle-specific mappings handle quoted names, bounded key columns, CLOB-backed JSON, JSON path access and Boolean predicates. Config writes use MERGE. Group and team queries use recursive UNION ALL with cycle detection and deduplication. Group and team hierarchy changes take a transaction-scoped `DBMS_LOCK` user lock, like the PostgreSQL advisory lock, with a 15-second wait. It serializes hierarchy changes only, so team member updates and other row writes keep running. Grant `EXECUTE ON DBMS_LOCK` to the runtime account to use it. Without the grant the service logs a warning once and locks the group or team table in exclusive mode instead, which also holds back other writes to that table. Verify these operations as the runtime account before enabling cross-schema writes. Avoid granting broad system privileges to resolve a lock failure.

Timer, automation and calendar workers claim due rows with `FETCH FIRST n ROWS ONLY FOR UPDATE SKIP LOCKED`. Oracle 23ai runs it as `FOR UPDATE STOPKEY`: rows that another worker holds are skipped and the next due rows are returned. A release that rejects the statement with ORA-02014 falls back to a candidate subquery, where rows locked elsewhere use up the limit until that worker commits. Calendar claims filter due subscriptions in SQL and lock only those.

Oracle checks the JSON type of the internal chat flag. Store a Boolean. The string "true" does not count as true on Oracle or SQLite and may be coerced to true on PostgreSQL. Knowledge searches extract the body as a CLOB before applying the search window.

The `oracle23ai` vector client raises database errors from `search`, `query` and `get` instead of returning an empty result, so retrieval logs the failed collections. `None` means that nothing matched. It writes with array DML, one round trip per 500 rows. It sends chunk text as an inline LONG bind and metadata as native JSON, so text and metadata of any size are stored. Upsert deletes the given IDs and inserts the new rows in one transaction, and the last duplicate ID wins. Reads fetch CLOBs as strings and return metadata through `JSON_SERIALIZE`, so numbers keep their Python types. `get()` and `query()` without a limit return every row. An empty ID list deletes nothing. Metadata filter keys must be simple identifiers in every operation.

Oracle compares webhook tokens in full. Chat titles, note titles and knowledge filenames sort by the first 1,000 characters, with ID as the tie breaker. Config repair retains conflicting legacy rows for review. Task title and due date sorts also use bounded text keys.

### OAuth and webhook deployment

Stop old workers before upgrading. SQLite and PostgreSQL apply `b2f9a8126d37` and `f83db73206ad` after `7d2f4b9c1e60`. Oracle applies `owui_0004` to `owui_0006`. Each direct membership may have a manual grant and multiple OAuth providers. OAuth leaves groups in `OAUTH_BLOCKED_GROUPS` untouched: their existing grants, including OAuth grants, stay until an administrator removes them. An explicit empty array revokes all unblocked grants from that provider. A SCIM full member list that keeps an OAuth member turns the membership into an independent manual grant, as an explicit SCIM add does. With `ENABLE_OAUTH_ROLE_MANAGEMENT`, an explicit empty roles array denies login, or makes the user a `user` when `OAUTH_ALLOWED_ROLES` contains `*`; a missing roles claim keeps the current role. As upstream, the only account and the first sign-up still become `admin` whatever the roles claim says, so an instance cannot lock itself out. Manual grants and grants from other providers still confer access. An unreadable claim denies login when the provider has unblocked grants to verify. Blank entries next to group names are ignored. A role demotion from the IdP is saved even when the login is then denied.

With `OAUTH_MERGE_ACCOUNTS_BY_EMAIL`, automatic linking requires a matching `email` claim and the boolean claim `email_verified: true`. SAML attributes are text, so SAML sign-ins are never linked by email. An administrator must clear the old link after an IdP account is recreated with a different subject.

Pre-upgrade memberships have no reliable source. A subsequent login cannot prove that a local grant should be discarded. Before rollout, back up the schema and reconcile these rows against administrator records and IdP assignments. Run from the repository root with `PYTHONPATH=backend` and the intended runtime database settings. Keep the CSV files private.

1. Run `python scripts/reconcile_oauth_memberships.py > inventory.csv`. Review the membership, group and user IDs. Remove obsolete access through administration. Keep manual grants and uncertain rows out of the import.
2. Create `reviewed.csv` with the same header. Include only confirmed OAuth-only memberships and fill `provider` with the exact configured provider key. The import retains any additional provider grants already recorded.
3. Run `python scripts/reconcile_oauth_memberships.py --reviewed reviewed.csv` to validate. Add `--apply` to commit in one transaction. A stale ID, changed owner or duplicate aborts the batch. The tool assigns provenance only. It does not contact an IdP or revoke an existing session.
4. Verify removal on a test account by signing in with an explicit empty group list. Check other-provider and manual access separately. A remaining unattributed row continues to grant access until reviewed.

Reconnect MCP OAuth clients after upgrade, including connections made with an earlier build of this branch. Connector URL, registration or effective scope changes invalidate existing grants for use by that connector. Token exchanges use the registered endpoint and require it to respond directly, without redirects. Disabled or inaccessible connections cannot start authorization.

Channel webhook, automation hook and published calendar paths are excluded from FastAPI tracing and masked in application access and audit logs. Configure equivalent redaction on proxies and external monitoring systems. Rotate tokens that may have appeared in historical logs or traces.

### Regression tests

Run from the repository root with the standard backend dependencies, a test `WEBUI_SECRET_KEY` and `PYTHONPATH=backend`. The first command uses temporary SQLite storage and mocked external requests. `test_metadata_dialects.py` runs the same checks on SQLite, PostgreSQL or Oracle, selected by `DATABASE_URL`. The Oracle commands write permanent fixtures and require a disposable, initially empty local Oracle Free owner named `OWUI_TEST_*`. Set `DATABASE_URL` to its `oracle+oracledb` URL at `127.0.0.1:1521/?service_name=FREEPDB1` and disable Wallet mode.

```sh
python scripts/test_plugin_failures.py
python scripts/test_oracle_migrations.py
python scripts/test_oracle_metadata.py
python scripts/test_metadata_dialects.py
python scripts/test_oracle_vector.py
```

`test_oracle_groups.py` and `test_oracle_locks.py` need migrated owners named `OWUI_GROUPCHECK` and `OWUI_LOCKCHECK`. Run them once with `EXECUTE ON DBMS_LOCK` granted and once without it to cover the user lock and the table lock fallback.

### SQLite rehearsal

Stop writes, create a consistent SQLite backup and verify its integrity. Inventory all tables. Migrate related rows together, including `chat_message` for message bodies. Keep the SQLite Alembic revision separate. Compare counts and normalized row hashes before committing. Test password sign-in, chat retrieval and a restart. File storage, indexes and external models need independent verification. Do not infer production migration coverage from an empty table or a small fixture.

### Source map

All paths are relative to `backend/open_webui/`.

| Module                               | Oracle behavior to verify                                                                                                                                                                                                     |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `internal/db.py`                     | Applies Wallet arguments to both sync and async engines. Registers metadata hooks. The recursive query helper uses CYCLE and DISTINCT on Oracle.                                                                              |
| `internal/oracle_compatibility.py`   | Validates Wallet settings. Handles reserved table names, constrained key widths, duplicate indexes, JSON null and path reads, and Boolean comparisons.                                                                        |
| `models/config.py`                   | Formats the MERGE target from the mapped table and its schema. In a concurrent primary-key race, seeding preserves the committed value and explicit upsert applies the requested value. Other keys in the batch must survive. |
| `models/groups.py`                   | Uses the recursive helper for ancestors, descendants and inherited user memberships. Takes the hierarchy lock through `DBMS_LOCK`, or a table lock without the grant.                                                         |
| `models/teams.py`                    | Uses the same helper for parent and child teams.                                                                                                                                                                              |
| `internal/db.py` `claim_rows`        | Claims due timers, automations and calendars with FOR UPDATE STOPKEY, or the ORA-02014 fallback.                                                                                                                              |
| `retrieval/vector/dbs/oracle23ai.py` | Array DML with LONG text and native JSON binds, CLOB fetches as strings, unlimited `get` and `query`, validated filter keys.                                                                                                  |

For a separate schema owner, set `DATABASE_SCHEMA` to the exact owner name. Grant the application account only the necessary object privileges. Test with a same-named config table in the login schema and verify that it is unchanged. This setting applies to ORM metadata. The vector client's raw SQL uses the connected account's current schema.

### Known limits

- IDs, tags, prompt commands and model IDs are limited to 255 characters. Names are limited to 4,000 bytes with the default `MAX_STRING_SIZE`, about 1,333 Korean characters.
- Two root folders of one knowledge base cannot share a name.
- Very large ID lists parse slowly. Expect delays for groups with more than about 8,000 direct members.

### Compatibility boundary

The original 90 migrations are still used by SQLite and PostgreSQL. The Oracle baseline represents upstream revision `7d2f4b9c1e60`. It does not convert arbitrary historical databases. On upstream updates, review any new data conversions, add corresponding Oracle revisions and update the compatibility guard only after testing. Offline SQL generation, stamping and automatic downgrade are unsupported.
