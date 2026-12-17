"""Single-table inserts that ignore only the requested composite unique key."""

from sqlalchemy import insert, select


async def insert_unique(db, model, keys, rows, returning=None):
    dialect = db.get_bind().dialect
    if dialect.name == 'oracle':
        # Oracle's semantic hint checks one unique index even under concurrent
        # inserts. An unrelated unique or check constraint still raises.
        table = model.__table__
        quote = dialect.identifier_preparer.quote
        columns = ', '.join(quote(table.c[key].name) for key in keys)
        statement = insert(table).prefix_with(f'/*+ IGNORE_ROW_ON_DUPKEY_INDEX({quote(table.name)} ({columns})) */')
        ordered = sorted(rows, key=lambda row: tuple(row[key] for key in keys))
        await db.execute(statement, ordered)
        if returning is None:
            return
        # Oracle rowcount cannot identify ignored rows. Both returning callers
        # generate fresh UUIDs per attempt. Only new IDs exist in this transaction.
        ids = [row['id'] for row in ordered]
        inserted = set()
        for start in range(0, len(ids), 1000):
            query = select(returning).where(table.c.id.in_(ids[start : start + 1000]))
            inserted.update((await db.scalars(query)).all())
        return inserted

    if dialect.name == 'sqlite':
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    elif dialect.name == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:
        raise ValueError(f'Unsupported insert dialect: {dialect.name}')
    statement = dialect_insert(model).on_conflict_do_nothing(index_elements=keys)
    if returning is None:
        await db.execute(statement, rows)
        return
    result = await db.execute(statement.returning(returning), rows)
    return set(result.scalars())
