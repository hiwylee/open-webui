"""
Oracle Compatibility Layer for Open WebUI

자동으로 SQLAlchemy 타입을 Oracle 호환으로 변환합니다:
- VARCHAR2 길이 없으면 기본값(4000) 설정
- JSON → JSONField (CLOB 기반) 변환
- SMALLINT → NUMBER 변환
"""

import logging
from sqlalchemy import String, JSON, SmallInteger
from sqlalchemy.types import TypeDecorator

log = logging.getLogger(__name__)


def patch_oracle_type_compiler():
    """
    SQLAlchemy의 Oracle 타입 컴파일러를 패치하여 자동 호환성 제공
    """
    try:
        from sqlalchemy.dialects.oracle import base as oracle_base
        from sqlalchemy.dialects.oracle import oracledb as oracle_oracledb
        import json

        # Add JSON serializer/deserializer to Oracle dialect (required for JSONField)
        if not hasattr(oracle_oracledb.OracleDialect_oracledb, '_json_deserializer'):
            oracle_oracledb.OracleDialect_oracledb._json_deserializer = json.loads
            log.info("✓ Added _json_deserializer to Oracle dialect")

        if not hasattr(oracle_oracledb.OracleDialect_oracledb, '_json_serializer'):
            oracle_oracledb.OracleDialect_oracledb._json_serializer = json.dumps
            log.info("✓ Added _json_serializer to Oracle dialect")

        # 원본 메서드 저장
        original_visit_VARCHAR = oracle_base.OracleTypeCompiler.visit_VARCHAR
        original_visit_STRING = oracle_base.OracleTypeCompiler.visit_STRING

        def visit_VARCHAR_with_default(self, type_, **kw):
            """VARCHAR2에 길이가 없으면 4000으로 설정"""
            if type_.length is None:
                log.debug(f"Setting default VARCHAR2 length: 4000")
                type_.length = 4000
            return original_visit_VARCHAR(self, type_, **kw)

        def visit_STRING_with_default(self, type_, **kw):
            """String에 길이가 없으면 4000으로 설정"""
            if type_.length is None:
                log.debug(f"Setting default String length: 4000")
                type_.length = 4000
            return original_visit_STRING(self, type_, **kw)

        # 패치 적용
        oracle_base.OracleTypeCompiler.visit_VARCHAR = visit_VARCHAR_with_default
        oracle_base.OracleTypeCompiler.visit_STRING = visit_STRING_with_default

        # Patch identifier preparer to quote reserved words
        original_format_table = oracle_base.OracleIdentifierPreparer.format_table

        ORACLE_RESERVED_WORDS_EXTRA = {'FILE', 'GROUP', 'PROMPT'}

        def format_table_with_reserved_words(self, table, use_schema=True, name=None):
            """Format table name, quoting reserved words"""
            # Get the table name
            table_name = name if name else (table.name if hasattr(table, 'name') else str(table))

            # Check if it's a reserved word that needs quoting
            if table_name.upper() in ORACLE_RESERVED_WORDS_EXTRA:
                # Force quoting by setting quote to True
                if hasattr(table, 'name'):
                    from sqlalchemy.sql import quoted_name
                    if not isinstance(table.name, quoted_name):
                        table.name = quoted_name(table_name, True)

            return original_format_table(self, table, use_schema, name)

        oracle_base.OracleIdentifierPreparer.format_table = format_table_with_reserved_words

        log.info("✓ Oracle type compiler patched successfully")
        return True

    except Exception as e:
        log.warning(f"Failed to patch Oracle type compiler: {e}")
        return False


def fix_metadata_for_oracle(metadata):
    """
    SQLAlchemy 메타데이터를 순회하며 Oracle 호환 타입으로 변환

    Args:
        metadata: SQLAlchemy MetaData 객체
    """
    from open_webui.internal.db import JSONField
    from sqlalchemy import Text, Integer, Boolean

    # Oracle reserved words that need quoting
    ORACLE_RESERVED_WORDS = {
        'FILE', 'USER', 'GROUP', 'PROMPT', 'TABLE', 'VIEW', 'INDEX',
        'COMMENT', 'SESSION', 'LOCK', 'LEVEL', 'SIZE', 'DATE', 'MODE',
        'ACCESS', 'AUDIT', 'CLUSTER', 'COLUMN', 'COMPRESS', 'CONNECT',
        'RESOURCE', 'TRIGGER', 'UID'
    }

    # Quote reserved word table names using SQLAlchemy's quote mechanism
    for table_name, table in metadata.tables.items():
        if table_name.upper() in ORACLE_RESERVED_WORDS:
            log.debug(f"  Setting quote=True for reserved word table: {table_name}")
            # Force table name quoting by setting quote attribute
            from sqlalchemy import Table
            if hasattr(table, 'quote'):
                table.quote = True
            # Also set quote on the table name using quoted_name
            from sqlalchemy.sql import quoted_name
            if not isinstance(table.name, quoted_name):
                table.name = quoted_name(table_name, True)

    fixed_count = 0

    for table_name, table in metadata.tables.items():
        for column in table.columns:
            # Text 타입을 String(4000)으로 변환 (Oracle에서 CLOB은 PK/인덱스 불가)
            if isinstance(column.type, Text):
                log.debug(f"  {table_name}.{column.name}: Text → String(4000)")
                column.type = String(4000)
                fixed_count += 1

            # String 타입에 길이 추가
            elif isinstance(column.type, String):
                if column.type.length is None:
                    log.debug(f"  {table_name}.{column.name}: String → String(4000)")
                    column.type.length = 4000
                    fixed_count += 1

            # JSON 타입을 JSONField로 변환
            elif isinstance(column.type, JSON):
                log.debug(f"  {table_name}.{column.name}: JSON → JSONField")
                column.type = JSONField()
                fixed_count += 1

            # Boolean을 Integer로 변환 (Oracle은 Boolean 없음, SMALLINT로 컴파일됨)
            elif isinstance(column.type, Boolean):
                log.debug(f"  {table_name}.{column.name}: Boolean → Integer")
                column.type = Integer()
                fixed_count += 1

            # SMALLINT를 일반 Integer로 변환 (Oracle은 SMALLINT 없음)
            elif isinstance(column.type, SmallInteger):
                log.debug(f"  {table_name}.{column.name}: SmallInteger → Integer")
                column.type = Integer()
                fixed_count += 1

    # Remove redundant UNIQUE constraints on PRIMARY KEY columns
    # Oracle doesn't allow both PRIMARY KEY and UNIQUE on the same column
    from sqlalchemy import UniqueConstraint

    removed_constraints = 0
    for table_name, table in metadata.tables.items():
        # Get primary key column names
        pk_columns = {col.name for col in table.primary_key.columns}

        # Find and remove unique constraints on PK columns
        constraints_to_remove = []
        for constraint in table.constraints:
            # Check if this is a UniqueConstraint (not PrimaryKeyConstraint)
            if isinstance(constraint, UniqueConstraint) and len(constraint.columns) == 1:
                col = list(constraint.columns)[0]
                # If this unique constraint is on a PK column, mark for removal
                if col.name in pk_columns:
                    constraints_to_remove.append(constraint)

        for constraint in constraints_to_remove:
            col_name = list(constraint.columns)[0].name
            log.debug(f"  {table_name}.{col_name}: Removing redundant UNIQUE (PK already unique)")
            table.constraints.remove(constraint)
            removed_constraints += 1

    if fixed_count > 0:
        log.info(f"✓ Fixed {fixed_count} columns for Oracle compatibility")

    if removed_constraints > 0:
        log.info(f"✓ Removed {removed_constraints} redundant UNIQUE constraints on PK columns")

    return fixed_count + removed_constraints


def apply_oracle_compatibility(engine, metadata=None):
    """
    Oracle 호환성 레이어를 적용

    Args:
        engine: SQLAlchemy Engine 객체
        metadata: (선택) SQLAlchemy MetaData 객체

    Returns:
        bool: 성공 여부
    """
    if not engine.dialect.name.startswith('oracle'):
        log.debug("Not an Oracle database, skipping compatibility layer")
        return False

    log.info("Applying Oracle compatibility layer...")

    # 1. 타입 컴파일러 패치
    patch_success = patch_oracle_type_compiler()

    # 2. 메타데이터 수정 (제공된 경우)
    metadata_fixed = 0
    if metadata:
        metadata_fixed = fix_metadata_for_oracle(metadata)

    log.info(f"✓ Oracle compatibility applied (patch={patch_success}, fixed={metadata_fixed})")

    return True


def create_oracle_compatible_engine(url, **kwargs):
    """
    Oracle 호환성이 적용된 엔진 생성

    Args:
        url: 데이터베이스 URL
        **kwargs: create_engine에 전달할 추가 인자

    Returns:
        SQLAlchemy Engine
    """
    from sqlalchemy import create_engine

    engine = create_engine(url, **kwargs)

    if engine.dialect.name.startswith('oracle'):
        apply_oracle_compatibility(engine)

    return engine
