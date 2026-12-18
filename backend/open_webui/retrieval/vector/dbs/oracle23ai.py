"""
NOTE: This vector database integration is community-supported and maintained on a best-effort basis.

Oracle 23ai Vector Database Client - Fixed Version

# .env
VECTOR_DB = "oracle23ai"

## DBCS or oracle 23ai free
ORACLE_DB_USE_WALLET =  false
ORACLE_DB_USER = "DEMOUSER"
ORACLE_DB_PASSWORD = "Welcome123456"
ORACLE_DB_DSN = "localhost:1521/FREEPDB1"

## ADW or ATP
# ORACLE_DB_USE_WALLET =  true
# ORACLE_DB_USER = "DEMOUSER"
# ORACLE_DB_PASSWORD = "Welcome123456"
# ORACLE_DB_DSN = "medium"
# ORACLE_DB_DSN = "(description=  (retry_count=3)(retry_delay=3)(address=(protocol=tcps)(port=1522)(host=xx.oraclecloud.com))(connect_data=(service_name=yy.adb.oraclecloud.com))(security=(ssl_server_dn_match=no)))"
# ORACLE_WALLET_DIR = "/home/opc/adb_wallet"
# ORACLE_WALLET_PASSWORD = "Welcome1"

ORACLE_VECTOR_LENGTH = 768

ORACLE_DB_POOL_MIN = 2
ORACLE_DB_POOL_MAX = 10
ORACLE_DB_POOL_INCREMENT = 1
"""

import array
import json
import logging
import os
import re
import time
from decimal import Decimal
from typing import Any, Dict, List, Optional, Union

import oracledb
from open_webui.config import (
    ORACLE_DB_DSN,
    ORACLE_DB_PASSWORD,
    ORACLE_DB_POOL_INCREMENT,
    ORACLE_DB_POOL_MAX,
    ORACLE_DB_POOL_MIN,
    ORACLE_DB_USE_WALLET,
    ORACLE_DB_USER,
    ORACLE_VECTOR_LENGTH,
    ORACLE_WALLET_DIR,
    ORACLE_WALLET_PASSWORD,
)
from open_webui.retrieval.vector.main import (
    GetResult,
    SearchResult,
    VectorDBBase,
    VectorItem,
)
from open_webui.retrieval.vector.utils import iter_filter_conditions, process_metadata
from open_webui.utils.json_codec import JSONCodec

log = logging.getLogger(__name__)
_SAFE_METADATA_KEY_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$')


# Rows per array DML round trip. Each executemany() sends one batch.
_BATCH_SIZE = 500
# Rows fetched per round trip for get() and query().
_FETCH_SIZE = 1000
# Metadata is stored as native JSON (OSON) and read back as text so that numbers keep their
# Python types (int/float), as with the other vector backends.
_ROW_COLUMNS = 'dc.id, dc.text, JSON_SERIALIZE(dc.vmetadata RETURNING CLOB)'


def _metadata_where(filter: Optional[dict]) -> tuple[str, dict[str, Any]]:
    """Validated metadata conditions for an aliased document_chunk dc. Keys are spliced into the JSON path."""
    clause = ''
    params: dict[str, Any] = {}
    for i, (key, op, value) in enumerate(iter_filter_conditions(filter)):
        if not isinstance(key, str) or not _SAFE_METADATA_KEY_RE.fullmatch(key):
            raise ValueError(f'Invalid Oracle metadata filter key: {key!r}')
        json_value = f"JSON_VALUE(dc.vmetadata, '$.{key}' RETURNING VARCHAR2(4000))"
        if op == '$in':
            names = [f'value_{i}_{j}' for j, _ in enumerate(value)]
            clause += f' AND {json_value} IN ({", ".join(f":{name}" for name in names)})' if names else ' AND 1 = 0'
            params.update({name: str(item) for name, item in zip(names, value)})
        else:
            name = f'value_{i}'
            clause += f' AND {json_value} = :{name}'
            params[name] = str(value)
    return clause, params


class Oracle23aiClient(VectorDBBase):
    """
    Oracle Vector Database Client for vector similarity search using Oracle Database 23ai.

    This client provides an interface to store, retrieve, and search vector embeddings
    in an Oracle database. It uses connection pooling for efficient database access
    and supports vector similarity search operations.

    Attributes:
        pool: Connection pool for Oracle database connections
    """

    def __init__(self) -> None:
        """
        Initialize the Oracle23aiClient with a connection pool.

        Creates a connection pool with configurable min/max connections, initializes
        the database schema if needed, and sets up necessary tables and indexes.

        Raises:
            ValueError: If required configuration parameters are missing
            Exception: If database initialization fails
        """
        self.pool = None

        try:
            # Create the appropriate connection pool based on DB type
            if ORACLE_DB_USE_WALLET:
                self._create_adb_pool()
            else:  # DBCS
                self._create_dbcs_pool()

            dsn = ORACLE_DB_DSN
            log.info('Creating Connection Pool [%s:**@%s]', ORACLE_DB_USER, dsn)

            with self.get_connection() as connection:
                log.info('Connection version: %s', connection.version)
                self._initialize_database(connection)

            log.info('Oracle Vector Search initialization complete.')
        except Exception as e:
            log.exception(f'Error during Oracle Vector Search initialization: {e}')
            raise

    def _create_adb_pool(self) -> None:
        """
        Create connection pool for Oracle Autonomous Database.

        Uses wallet-based authentication.
        """
        self.pool = oracledb.create_pool(
            user=ORACLE_DB_USER,
            password=ORACLE_DB_PASSWORD,
            dsn=ORACLE_DB_DSN,
            min=ORACLE_DB_POOL_MIN,
            max=ORACLE_DB_POOL_MAX,
            increment=ORACLE_DB_POOL_INCREMENT,
            config_dir=ORACLE_WALLET_DIR,
            wallet_location=ORACLE_WALLET_DIR,
            wallet_password=ORACLE_WALLET_PASSWORD,
        )
        log.info('Created ADB connection pool with wallet authentication.')

    def _create_dbcs_pool(self) -> None:
        """
        Create connection pool for Oracle Database Cloud Service.

        Uses basic authentication without wallet.
        """
        self.pool = oracledb.create_pool(
            user=ORACLE_DB_USER,
            password=ORACLE_DB_PASSWORD,
            dsn=ORACLE_DB_DSN,
            min=ORACLE_DB_POOL_MIN,
            max=ORACLE_DB_POOL_MAX,
            increment=ORACLE_DB_POOL_INCREMENT,
        )
        log.info('Created DB connection pool with basic authentication.')

    def get_connection(self):
        """
        Acquire a connection from the connection pool with retry logic.

        Returns:
            connection: A database connection with output type handler configured
        """
        max_retries = 3
        for attempt in range(max_retries):
            try:
                connection = self.pool.acquire()
                connection.outputtypehandler = self._output_type_handler
                return connection
            except oracledb.DatabaseError as e:
                (error_obj,) = e.args
                log.exception(f'Connection attempt {attempt + 1} failed: {error_obj.message}')

                if attempt < max_retries - 1:
                    wait_time = 2**attempt
                    log.info('Retrying in %s seconds...', wait_time)
                    time.sleep(wait_time)
                else:
                    raise

    def _output_type_handler(self, cursor, metadata):
        """
        Handle Oracle vector type conversion.

        Args:
            cursor: Oracle database cursor
            metadata: Metadata for the column

        Returns:
            A variable with appropriate conversion for vector types
        """
        if metadata.type_code is oracledb.DB_TYPE_VECTOR:
            return cursor.var(metadata.type_code, arraysize=cursor.arraysize, outconverter=list)
        if metadata.type_code is oracledb.DB_TYPE_CLOB:
            # Fetch CLOBs inline as str. LOB locators need a round trip per value and
            # can't be read once the connection has gone back to the pool.
            return cursor.var(oracledb.DB_TYPE_LONG, arraysize=cursor.arraysize)

    def _initialize_database(self, connection) -> None:
        """
        Initialize database schema, tables and indexes.

        Creates the document_chunk table and necessary indexes if they don't exist.

        Args:
            connection: Oracle database connection

        Raises:
            Exception: If schema initialization fails
        """
        with connection.cursor() as cursor:
            try:
                log.info('Creating Table document_chunk')
                cursor.execute(
                    """
                    BEGIN
                        EXECUTE IMMEDIATE '
                            CREATE TABLE IF NOT EXISTS document_chunk (
                                id VARCHAR2(255) PRIMARY KEY,
                                collection_name VARCHAR2(255) NOT NULL,
                                text CLOB,
                                vmetadata JSON,
                                vector vector(*, float32)
                            )
                        ';
                    EXCEPTION
                        WHEN OTHERS THEN
                            IF SQLCODE != -955 THEN
                                RAISE;
                            END IF;
                    END;
                """
                )

                log.info('Creating Index document_chunk_collection_name_idx')
                cursor.execute(
                    """
                    BEGIN
                        EXECUTE IMMEDIATE '
                            CREATE INDEX IF NOT EXISTS document_chunk_collection_name_idx
                            ON document_chunk (collection_name)
                        ';
                    EXCEPTION
                        WHEN OTHERS THEN
                            IF SQLCODE != -955 THEN
                                RAISE;
                            END IF;
                    END;
                """
                )

                log.info('Creating VECTOR INDEX document_chunk_vector_ivf_idx')
                cursor.execute(
                    """
                    BEGIN
                        EXECUTE IMMEDIATE '
                            CREATE VECTOR INDEX IF NOT EXISTS document_chunk_vector_ivf_idx 
                            ON document_chunk(vector) 
                            ORGANIZATION NEIGHBOR PARTITIONS
                            DISTANCE COSINE
                            WITH TARGET ACCURACY 95
                            PARAMETERS (TYPE IVF, NEIGHBOR PARTITIONS 100)
                        ';
                    EXCEPTION
                        WHEN OTHERS THEN
                            IF SQLCODE != -955 THEN
                                RAISE;
                            END IF;
                    END;
                """
                )

                connection.commit()
                log.info('Database initialization completed successfully.')

            except Exception as e:
                connection.rollback()
                log.exception(f'Error during database initialization: {e}')
                raise

    def check_vector_length(self) -> None:
        """
        Check vector length compatibility (placeholder).

        This method would check if the configured vector length matches the database schema.
        Currently implemented as a placeholder.
        """
        pass

    def _vector_to_blob(self, vector: List[float]) -> bytes:
        """
        Convert a vector to Oracle BLOB format.

        Args:
            vector (List[float]): The vector to convert

        Returns:
            bytes: The vector in Oracle BLOB format
        """
        return array.array('f', vector)

    def adjust_vector_length(self, vector: List[float]) -> List[float]:
        """
        Adjust vector to the expected length if needed.

        Args:
            vector (List[float]): The vector to adjust

        Returns:
            List[float]: The adjusted vector
        """
        return vector

    def _decimal_handler(self, obj):
        """
        Handle Decimal objects for JSON serialization.

        Args:
            obj: Object to serialize

        Returns:
            float: Converted decimal value

        Raises:
            TypeError: If object is not JSON serializable
        """
        if isinstance(obj, Decimal):
            return float(obj)
        raise TypeError(f'{obj} is not JSON serializable')

    def _metadata_to_json(self, metadata: Dict) -> str:
        """
        Convert metadata dictionary to JSON string.

        Args:
            metadata (Dict): Metadata dictionary

        Returns:
            str: JSON representation of metadata
        """
        return json.dumps(process_metadata(metadata), default=self._decimal_handler) if metadata else '{}'

    def _json_to_metadata(self, json_str: str) -> Dict:
        """
        Convert JSON string to metadata dictionary.

        Args:
            json_str (str): JSON string

        Returns:
            Dict: Metadata dictionary
        """
        return JSONCodec.loads(json_str) if json_str else {}

    def _item_rows(self, collection_name: str, items: List[VectorItem]) -> List[Dict[str, Any]]:
        return [
            {
                'id': item['id'],
                'collection_name': collection_name,
                'text': item['text'],
                # Bound as native JSON (OSON): no text parsing and no 4000-byte VARCHAR2 limit.
                'metadata': process_metadata(item['metadata']) if item['metadata'] else {},
                'vector': self._vector_to_blob(item['vector']),
            }
            for item in items
        ]

    def _insert_rows(self, cursor, rows: List[Dict[str, Any]]) -> None:
        """Array DML: one round trip per batch instead of one per row."""
        for start in range(0, len(rows), _BATCH_SIZE):
            # LONG sends text of any length inline. A CLOB bind would create a temporary LOB per row.
            cursor.setinputsizes(text=oracledb.DB_TYPE_LONG, metadata=oracledb.DB_TYPE_JSON)
            cursor.executemany(
                """
                INSERT INTO document_chunk (id, collection_name, text, vmetadata, vector)
                VALUES (:id, :collection_name, :text, :metadata, :vector)
                """,
                rows[start : start + _BATCH_SIZE],
            )

    def _get_result(self, rows) -> Optional[GetResult]:
        if not rows:
            return None
        return GetResult(
            ids=[[row[0] for row in rows]],
            documents=[['' if row[1] is None else row[1] for row in rows]],
            metadatas=[[self._json_to_metadata(row[2]) for row in rows]],
        )

    def insert(self, collection_name: str, items: List[VectorItem]) -> None:
        """
        Insert vector items into the database with array DML.

        Raises:
            Exception: If insertion fails, including a duplicate ID. Nothing is committed then.
        """
        log.debug("Inserting %s items into collection '%s'.", len(items), collection_name)
        if not items:
            return

        with self.get_connection() as connection:
            try:
                with connection.cursor() as cursor:
                    self._insert_rows(cursor, self._item_rows(collection_name, items))
                connection.commit()
                log.debug("Successfully inserted %s items into collection '%s'.", len(items), collection_name)

            except Exception as e:
                connection.rollback()
                log.exception(f'Error during insert: {e}')
                raise

    def upsert(self, collection_name: str, items: List[VectorItem]) -> None:
        """
        Replace items with the same IDs or insert them, in one transaction.

        Deletes the existing rows by primary key and inserts the new ones with array DML.
        A MERGE cannot take the inline LONG text bind, and a CLOB bind costs a temporary LOB per row.

        Raises:
            Exception: If the upsert fails. Nothing is committed then.
        """
        log.debug("Upserting %s items into collection '%s'.", len(items), collection_name)
        if not items:
            return

        rows = self._item_rows(collection_name, items)
        # The last occurrence of an ID wins, as with consecutive MERGE statements.
        rows = list({row['id']: row for row in rows}.values())
        with self.get_connection() as connection:
            try:
                with connection.cursor() as cursor:
                    for start in range(0, len(rows), _BATCH_SIZE):
                        cursor.executemany(
                            'DELETE FROM document_chunk WHERE id = :id',
                            [{'id': row['id']} for row in rows[start : start + _BATCH_SIZE]],
                        )
                    self._insert_rows(cursor, rows)
                connection.commit()
                log.debug("Successfully upserted %s items into collection '%s'.", len(items), collection_name)

            except Exception as e:
                connection.rollback()
                log.exception(f'Error during upsert: {e}')
                raise

    def search(
        self,
        collection_name: str,
        vectors: List[List[Union[float, int]]],
        filter: Optional[dict] = None,
        limit: int = 10,
    ) -> Optional[SearchResult]:
        """
        Search for similar vectors in the database.

        Performs vector similarity search using cosine distance.

        Args:
            collection_name (str): Name of the collection to search
            vectors (List[List[Union[float, int]]]): Query vectors to find similar items for
            limit (int): Maximum number of results to return per query

        Returns:
            Optional[SearchResult]: Search results containing ids, distances, documents, and metadata

        Example:
            >>> client = Oracle23aiClient()
            >>> query_vector = [0.1, 0.2, 0.3, ...]  # Must match VECTOR_LENGTH
            >>> results = client.search("my_collection", [query_vector], limit=5)
            >>> if results:
            ...     log.info(f"Found {len(results.ids[0])} matches")
            ...     for i, (id, dist) in enumerate(zip(results.ids[0], results.distances[0])):
            ...         log.info(f"Match {i+1}: id={id}, distance={dist}")
        """
        log.debug("Searching items from collection '%s' with limit %s.", collection_name, limit)

        try:
            if not vectors:
                log.warning('No vectors provided for search.')
                return None

            num_queries = len(vectors)
            filter_clause, filter_params = _metadata_where(filter)

            ids = [[] for _ in range(num_queries)]
            distances = [[] for _ in range(num_queries)]
            documents = [[] for _ in range(num_queries)]
            metadatas = [[] for _ in range(num_queries)]

            with self.get_connection() as connection:
                with connection.cursor() as cursor:
                    for qid, vector in enumerate(vectors):
                        vector_blob = self._vector_to_blob(vector)

                        cursor.execute(
                            f"""
                            SELECT {_ROW_COLUMNS},
                                VECTOR_DISTANCE(dc.vector, :query_vector, COSINE) as distance
                            FROM document_chunk dc
                            WHERE dc.collection_name = :collection_name{filter_clause}
                            ORDER BY VECTOR_DISTANCE(dc.vector, :query_vector, COSINE)
                            FETCH APPROX FIRST :limit ROWS ONLY
                        """,
                            {
                                'query_vector': vector_blob,
                                'collection_name': collection_name,
                                'limit': limit,
                                **filter_params,
                            },
                        )

                        results = cursor.fetchall()

                        for row in results:
                            ids[qid].append(row[0])
                            documents[qid].append('' if row[1] is None else row[1])
                            metadatas[qid].append(self._json_to_metadata(row[2]))
                            distances[qid].append((2.0 - float(row[3])) / 2.0)

            log.debug('Search completed. Found %s total results.', sum(len(ids[i]) for i in range(num_queries)))

            return SearchResult(ids=ids, distances=distances, documents=documents, metadatas=metadatas)

        except Exception as e:
            log.exception(f'Error during search: {e}')
            raise

    def query(self, collection_name: str, filter: Dict, limit: Optional[int] = None) -> Optional[GetResult]:
        """
        Query items based on metadata filters.

        Args:
            collection_name (str): Name of the collection to query
            filter (Dict[str, Any]): Metadata filters to apply
            limit (Optional[int]): Maximum number of results to return. None returns every match.

        Returns:
            Optional[GetResult]: Query results containing ids, documents, and metadata. None only when nothing matches.

        Raises:
            Exception: On database errors, so that callers can tell an outage from an empty result.
        """
        log.debug("Querying items from collection '%s' with filters.", collection_name)

        try:
            filter_clause, params = _metadata_where(filter)
            query = f'SELECT {_ROW_COLUMNS} FROM document_chunk dc WHERE dc.collection_name = :collection_name{filter_clause}'
            params['collection_name'] = collection_name
            if limit is not None:
                query += ' FETCH FIRST :limit ROWS ONLY'
                params['limit'] = max(int(limit), 0)

            with self.get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.arraysize = cursor.prefetchrows = _FETCH_SIZE
                    cursor.execute(query, params)
                    results = cursor.fetchall()

            if not results:
                log.debug('No results found for query.')
            return self._get_result(results)

        except Exception as e:
            log.exception(f'Error during query: {e}')
            raise

    def get(self, collection_name: str) -> Optional[GetResult]:
        """
        Get all items in a collection.

        Args:
            collection_name (str): Name of the collection to retrieve

        Returns:
            Optional[GetResult]: Result containing ids, documents, and metadata. None for an empty collection.

        Raises:
            Exception: On database errors, so that callers can tell an outage from an empty result.
        """

        try:
            with self.get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.arraysize = cursor.prefetchrows = _FETCH_SIZE
                    cursor.execute(
                        f'SELECT {_ROW_COLUMNS} FROM document_chunk dc WHERE dc.collection_name = :collection_name',
                        {'collection_name': collection_name},
                    )
                    results = cursor.fetchall()

            if not results:
                log.debug('No results found.')
            return self._get_result(results)

        except Exception as e:
            log.exception(f'Error during get: {e}')
            raise

    def delete(
        self,
        collection_name: str,
        ids: Optional[List[str]] = None,
        filter: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Delete items from a collection by IDs and/or metadata filters.

        An empty ID list deletes nothing. Without IDs and filters the whole collection is deleted.

        Raises:
            Exception: If deletion fails
        """
        log.debug("Deleting items from collection '%s'.", collection_name)
        if ids is not None and not ids:
            log.debug("No IDs given, nothing deleted from collection '%s'.", collection_name)
            return

        try:
            filter_clause, filter_params = _metadata_where(filter)
            query = f'DELETE FROM document_chunk dc WHERE dc.collection_name = :collection_name{filter_clause}'
            params = {'collection_name': collection_name, **filter_params}

            with self.get_connection() as connection:
                with connection.cursor() as cursor:
                    if ids:
                        # Array DML by primary key: one round trip per batch and one statement text.
                        query += ' AND dc.id = :id'
                        unique_ids = list(dict.fromkeys(ids))
                        deleted = 0
                        for start in range(0, len(unique_ids), _BATCH_SIZE):
                            cursor.executemany(
                                query, [{**params, 'id': id} for id in unique_ids[start : start + _BATCH_SIZE]]
                            )
                            deleted += cursor.rowcount
                    else:
                        cursor.execute(query, params)
                        deleted = cursor.rowcount
                connection.commit()

            log.info("Deleted %s items from collection '%s'.", deleted, collection_name)

        except Exception as e:
            log.exception(f'Error during delete: {e}')
            raise

    def reset(self) -> None:
        """
        Reset the database by deleting all items.

        Deletes all items from the document_chunk table.

        Raises:
            Exception: If reset fails

        Example:
            >>> client = Oracle23aiClient()
            >>> client.reset()  # Warning: Removes all data!
        """
        log.info('Resetting database - deleting all items.')

        try:
            with self.get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute('DELETE FROM document_chunk')
                    deleted = cursor.rowcount
                connection.commit()

            log.info("Reset complete. Deleted %s items from 'document_chunk' table.", deleted)

        except Exception as e:
            log.exception(f'Error during reset: {e}')
            raise

    def close(self) -> None:
        """
        Close the database connection pool.

        Properly closes the connection pool and releases all resources.

        Example:
            >>> client = Oracle23aiClient()
            >>> # After finishing all operations
            >>> client.close()
        """
        try:
            if hasattr(self, 'pool') and self.pool:
                self.pool.close()
                log.info('Oracle Vector Search connection pool closed.')
        except Exception as e:
            log.exception(f'Error closing connection pool: {e}')

    def has_collection(self, collection_name: str) -> bool:
        """
        Check if a collection exists.

        Args:
            collection_name (str): Name of the collection to check

        Returns:
            bool: True if the collection exists, False otherwise

        Example:
            >>> client = Oracle23aiClient()
            >>> if client.has_collection("my_collection"):
            ...     print("Collection exists!")
            ... else:
            ...     print("Collection does not exist.")
        """
        try:
            with self.get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT 1
                        FROM document_chunk
                        WHERE collection_name = :collection_name
                        FETCH FIRST 1 ROWS ONLY
                    """,
                        {'collection_name': collection_name},
                    )

                    # Stop at the first row of the collection index instead of counting them all.
                    return cursor.fetchone() is not None

        except Exception as e:
            log.exception(f'Error checking collection existence: {e}')
            return False

    def list_collections(self) -> List[str]:
        with self.get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute('SELECT DISTINCT collection_name FROM document_chunk')
                return [row[0] for row in cursor.fetchall()]

    def delete_collection(self, collection_name: str) -> None:
        """
        Delete an entire collection.

        Removes all items belonging to the specified collection.

        Args:
            collection_name (str): Name of the collection to delete

        Example:
            >>> client = Oracle23aiClient()
            >>> client.delete_collection("obsolete_collection")
        """
        log.debug("Deleting collection '%s'.", collection_name)

        try:
            with self.get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        DELETE FROM document_chunk 
                        WHERE collection_name = :collection_name
                    """,
                        {'collection_name': collection_name},
                    )

                    deleted = cursor.rowcount
                connection.commit()

            log.info("Collection '%s' deleted. Removed %s items.", collection_name, deleted)

        except Exception as e:
            log.exception(f"Error deleting collection '{collection_name}': {e}")
            raise
