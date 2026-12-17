"""Read-only checks for adopting an existing Oracle ORM baseline."""

from collections import defaultdict

from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.sql import operators


def verify_oracle_schema(connection, metadata, *, allow_missing_indexes=False, baseline=False):
    """Reject incompatible tables before recording a baseline. Ignore unrelated tables."""
    dialect = connection.dialect
    if dialect.name != 'oracle' or not metadata.tables:
        raise RuntimeError('Oracle baseline verification requires Oracle and populated model metadata')

    def name(identifier):
        # SQLAlchemy quotes reserved words and explicitly quoted lower-case names.
        rendered = dialect.identifier_preparer.quote(identifier)
        return str(identifier) if rendered.startswith('"') else str(identifier).upper()

    # Reading USER_* views separately avoids expensive cross-catalog joins on ADB.
    rows = connection.exec_driver_sql
    owner = rows('SELECT USER FROM dual').scalar_one()
    if metadata.schema and name(metadata.schema) != owner:
        raise RuntimeError('Oracle schema verification requires the schema owner')
    tables = {name(t.name): t for t in metadata.tables.values()}
    errors = []
    missing = set()
    physical = set(rows("SELECT table_name FROM user_tables WHERE temporary='N'").scalars())
    columns = defaultdict(dict)
    for table, column, *details in rows(
        """SELECT table_name, column_name, data_type, char_length, char_used,
                  data_precision, data_scale, nullable, default_length FROM user_tab_columns"""
    ):
        if table in tables and table in physical:
            columns[table][column] = details

    constraints = {
        key: (table, kind, ref_owner, ref, action)
        for key, table, kind, ref_owner, ref, action in rows(
            """SELECT constraint_name, table_name, constraint_type, r_owner, r_constraint_name, delete_rule
                 FROM user_constraints WHERE constraint_type IN ('P','U','R')
                  AND status='ENABLED' AND validated='VALIDATED'"""
        )
    }
    members = defaultdict(dict)
    for key, position, column in rows(
        'SELECT constraint_name,position,column_name FROM user_cons_columns ORDER BY constraint_name,position'
    ):
        members[key][position] = column
    keys = defaultdict(list)
    for key, (table, kind, ref_owner, ref, action) in constraints.items():
        target = constraints[ref][0] if ref in constraints else None
        for position, col in members[key].items():
            keys[table, kind, key].append((col, ref_owner, target, members[ref].get(position), action))

    checks = {
        (table, key): condition.strip()
        for table, key, condition in rows(
            """SELECT table_name, constraint_name, search_condition_vc FROM user_constraints
                WHERE constraint_type='C' AND generated='USER NAME'
                  AND status='ENABLED' AND validated='VALIDATED'"""
        )
        if condition is not None
    }

    # Oracle represents descending columns as hidden SYS_NC columns.
    expressions = {
        (index, position): str(expr).strip().strip('"')
        for index, position, expr in rows(
            'SELECT index_name,column_position,column_expression FROM user_ind_expressions'
        )
    }
    definitions = {
        index: (table, unique == 'UNIQUE', status)
        for index, table, unique, status in rows('SELECT index_name,table_name,uniqueness,status FROM user_indexes')
    }
    indexes = defaultdict(list)
    for index, position, col, direction in rows(
        'SELECT index_name,column_position,column_name,descend FROM user_ind_columns ORDER BY index_name,column_position'
    ):
        if index in definitions:
            table, unique, status = definitions[index]
            if status == 'VALID':
                indexes[table, index, unique].append((expressions.get((index, position), col), direction))

    for table, model in tables.items():
        actual = columns[table]
        if not actual:
            errors.append(f'{table}: missing table')
            continue
        for col in model.columns:
            key = name(col.name)
            if baseline and table == 'GROUP_MEMBER' and key in ('OAUTH_PROVIDER', 'EXTRA_OAUTH_PROVIDERS'):
                if key not in actual:
                    continue  # Added after the baseline
            if key not in actual:
                errors.append(f'{table}.{key}: missing column')
                continue
            dtype, length, unit, precision, scale, nullable, _ = actual.pop(key)
            expected = col.type.compile(dialect=dialect).upper()
            if expected.startswith(('VARCHAR2(', 'VARCHAR(')):
                minimum = col.type.length
                if baseline and (table, key) == ('NOTIFICATION', 'EVENT_KEY'):
                    minimum = 255  # owui_0002 predates the key widening
                valid = dtype == 'VARCHAR2' and length >= minimum and unit == 'C'
            elif expected in ('SMALLINT', 'INTEGER', 'NUMBER(19)', 'NUMBER(19, 0)'):
                minimum = 19 if expected.startswith('NUMBER') else 1 if expected == 'SMALLINT' else 10
                valid = dtype == 'NUMBER' and scale in (0, None) and (precision or 38) >= minimum
            else:
                valid = dtype == expected
            if not valid or (nullable == 'Y') != col.nullable:
                errors.append(f'{table}.{key}: expected {expected} nullable={col.nullable}, '
                              f'found {dtype} length={length} precision={precision} scale={scale} nullable={nullable}')
        for extra, details in actual.items():
            if details[-2] == 'N' and not details[-1]:
                errors.append(f'{table}.{extra}: unexpected required column')

        def unique_keys(kind):
            return {tuple(x[0] for x in group) for (t, k, _), group in keys.items() if t == table and k == kind}

        if unique_keys('P') != {tuple(name(c.name) for c in model.primary_key.columns)}:
            errors.append(f'{table}: primary key mismatch')
        expected_unique = {
            tuple(name(c.name) for c in con.columns) for con in model.constraints if isinstance(con, UniqueConstraint)
        }
        if unique_keys('U') != expected_unique:
            errors.append(f'{table}: unique constraint mismatch')
        for constraint in model.constraints:
            if isinstance(constraint, CheckConstraint) and constraint.name:
                if checks.get((table, name(constraint.name))) != str(constraint.sqltext).strip():
                    errors.append(f'{table}: missing or incompatible check {constraint.name}')
        expected_refs = {
            tuple((name(f.parent.name), owner, name(f.column.table.name), name(f.column.name),
                   f.ondelete or 'NO ACTION') for f in con.elements)
            for con in model.foreign_key_constraints
        }
        if {tuple(group) for (t, k, _), group in keys.items() if t == table and k == 'R'} != expected_refs:
            errors.append(f'{table}: foreign key mismatch')
        for index in model.indexes:
            expected_cols = []
            for expr in index.expressions:
                desc = getattr(expr, 'modifier', None) is operators.desc_op
                expected_cols.append((name(expr.element.name if desc else expr.name), 'DESC' if desc else 'ASC'))
            if not any(t == table and unique == index.unique and cols == expected_cols
                       for (t, _, unique), cols in indexes.items()):
                if allow_missing_indexes and not index.unique and name(index.name) not in definitions:
                    missing.add(name(index.name))
                else:
                    errors.append(f'{table}: missing or incompatible index {index.name}')

    if errors:
        raise RuntimeError(f'Oracle schema {owner} is incompatible ({len(errors)} differences): ' + '; '.join(errors[:15]))
    return missing
