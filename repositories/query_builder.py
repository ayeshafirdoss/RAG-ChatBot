"""
SQLAlchemy Core Query Builder
Provides a unified interface for building and executing SQL queries
"""
import logging
from typing import Optional, Dict, Any, List, Union, Tuple
from datetime import datetime
from urllib.parse import quote_plus
from sqlalchemy import create_engine, text, MetaData, Table, Column, select, insert, update, delete, inspect
from sqlalchemy.sql import func
from sqlalchemy.engine import Engine
from sqlalchemy.pool import QueuePool
import pymysql
from pymysql.connections import Connection
from pymysql.cursors import DictCursor
from utils.config import get_config

logger = logging.getLogger(__name__)

# Global SQLAlchemy engine
_sqlalchemy_engine: Optional[Engine] = None
_engine_lock = None


def _get_engine_lock():
    """Lazy initialization of lock"""
    global _engine_lock
    if _engine_lock is None:
        import threading
        _engine_lock = threading.Lock()
    return _engine_lock


def get_sqlalchemy_engine() -> Engine:
    """Get or create SQLAlchemy engine"""
    global _sqlalchemy_engine
    
    with _get_engine_lock():
        if _sqlalchemy_engine is None:
            db_config = get_config().get("database", {})
            
            # Build connection string for PyMySQL
            # URL-encode password to handle special characters like @, #, etc.
            user = db_config.get('user', 'root')
            password = quote_plus(str(db_config.get('password', '')))
            host = db_config.get('host', 'localhost')
            port = db_config.get('port', 3306)
            database = db_config.get('database', 'convoxcces_atp')
            charset = db_config.get('charset', 'utf8mb4')
            
            connection_string = (
                f"mysql+pymysql://{user}:{password}@"
                f"{host}:{port}/{database}"
                f"?charset={charset}"
            )
            
            _sqlalchemy_engine = create_engine(
                connection_string,
                poolclass=QueuePool,
                pool_size=db_config.get("pool_min_size", 10),
                max_overflow=db_config.get("pool_max_size", 30) - db_config.get("pool_min_size", 10),
                pool_pre_ping=True,
                echo=False
            )
            logger.info("SQLAlchemy engine created")
        
        return _sqlalchemy_engine


class QueryBuilder:
    """Unified query builder for SQL operations using SQLAlchemy Core"""
    
    def __init__(self):
        self.engine = get_sqlalchemy_engine()
        self.metadata = MetaData()
    
    def _build_where_clause(self, table: Table, where: Optional[Dict[str, Any]] = None):
        """Build WHERE clause from dictionary"""
        if not where:
            return None
        
        conditions = []
        for column_name, value in where.items():
            if column_name not in table.c:
                logger.warning(f"Column '{column_name}' not found in table '{table.name}', skipping")
                continue
            col = table.c[column_name]
            
            # Handle None/NULL values
            if value is None:
                conditions.append(col.is_(None))
                continue
            
            if isinstance(value, dict):
                # Complex condition: {'operator': '>', 'value': 5} or {'operator': 'IN', 'value': [1,2,3]}
                operator = value.get('operator', '=')
                val = value.get('value')
                
                if operator.upper() == 'IN':
                    conditions.append(col.in_(val))
                elif operator.upper() == 'NOT IN':
                    conditions.append(~col.in_(val))
                elif operator.upper() == 'LIKE':
                    conditions.append(col.like(val))
                elif operator.upper() == 'NOT LIKE':
                    conditions.append(~col.like(val))
                elif operator.upper() == 'IS NULL':
                    conditions.append(col.is_(None))
                elif operator.upper() == 'IS NOT NULL':
                    conditions.append(col.isnot(None))
                elif operator.upper() == '>':
                    conditions.append(col > val)
                elif operator.upper() == '>=':
                    conditions.append(col >= val)
                elif operator.upper() == '<':
                    conditions.append(col < val)
                elif operator.upper() == '<=':
                    conditions.append(col <= val)
                elif operator.upper() == '!=' or operator.upper() == '<>':
                    conditions.append(col != val)
                else:
                    conditions.append(col == val)
            else:
                # Simple equality
                conditions.append(col == value)
        
        if len(conditions) == 1:
            return conditions[0]
        elif len(conditions) > 1:
            # Combine with AND
            from sqlalchemy import and_
            return and_(*conditions)
        return None
    
    def execute_query(
        self,
        operation: str,
        table_name: str,
        columns: Optional[List[str]] = None,
        values: Optional[Dict[str, Any]] = None,
        where: Optional[Dict[str, Any]] = None,
        limit: Optional[int] = None,
        order_by: Optional[List[str]] = None,
        order_desc: bool = False,
        for_update: bool = False,
        skip_locked: bool = False,
        **kwargs
    ) -> Any:
        """
        Execute a query operation
        
        Args:
            operation: 'insert', 'select', 'update', 'delete', 'create', 'desc', 'show_create'
            table_name: Name of the table
            columns: For select: list of column names or ['*'] for all columns
            values: For insert/update: dict of {column: value}
            where: Dict of {column: value} or {column: {'operator': '>', 'value': 5}}
            limit: Limit number of results
            order_by: List of column names to order by
            order_desc: If True, order descending
            **kwargs: Additional arguments for specific operations
        
        Returns:
            For SELECT: List[Dict]
            For INSERT: lastrowid (int)
            For UPDATE/DELETE: rowcount (int)
            For CREATE/DESC: Dict with metadata
        """
        try:
            # Reflect table structure
            table = Table(table_name, self.metadata, autoload_with=self.engine)
            
            if operation.lower() == 'insert':
                return self._execute_insert(table, values or {})
            
            elif operation.lower() == 'select':
                return self._execute_select(
                    table, columns, where, limit, order_by, order_desc, for_update, skip_locked
                )
            
            elif operation.lower() == 'update':
                return self._execute_update(table, values or {}, where)
            
            elif operation.lower() == 'delete':
                return self._execute_delete(table, where, limit)
            
            elif operation.lower() == 'desc':
                return self._execute_desc(table_name)
            
            elif operation.lower() == 'show_create':
                return self._execute_show_create(table_name)
            
            else:
                raise ValueError(f"Unsupported operation: {operation}")
        
        except Exception as e:
            logger.error(f"Error executing {operation} on {table_name}: {e}", exc_info=True)
            raise
    
    def _execute_insert(self, table: Table, values: Dict[str, Any]) -> int:
        """Execute INSERT query"""
        # Handle NOW() for datetime fields - use func.now() if value is None and column has default
        processed_values = {}
        valid_columns = set(table.c.keys())
        for key, value in values.items():
            if key not in valid_columns:
                logger.warning(f"Column '{key}' not found in table '{table.name}', skipping insert value")
                continue
            if value is None:
                col = table.c[key]
                if col.server_default is not None or col.default is not None:
                    continue
            processed_values[key] = value
       
        stmt = insert(table).values(**processed_values)
        
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            conn.commit()
            return result.lastrowid
    
    def _execute_select(
        self,
        table: Table,
        columns: Optional[List[str]],
        where: Optional[Dict[str, Any]],
        limit: Optional[int],
        order_by: Optional[List[str]],
        order_desc: bool,
        for_update: bool = False,
        skip_locked: bool = False
    ) -> List[Dict[str, Any]]:
        """Execute SELECT query"""
        # Build column selection
        if columns and columns[0] == '*':
            cols = [table]
        elif columns:
            cols = []
            for col_name in columns:
                if col_name in table.c:
                    cols.append(table.c[col_name])
                else:
                    logger.warning(f"Column '{col_name}' not found in table '{table.name}', skipping")
            if not cols:
                cols = [table]  # Fallback to all columns if none found
        else:
            cols = [table]
        
        stmt = select(*cols)
        
        # Add WHERE clause
        where_clause = self._build_where_clause(table, where)
        if where_clause is not None:
            stmt = stmt.where(where_clause)
        
        # Add ORDER BY
        if order_by:
            for col_name in order_by:
                if col_name not in table.c:
                    logger.warning(f"Column '{col_name}' not found in table '{table.name}' for ORDER BY, skipping")
                    continue
                col = table.c[col_name]
                if order_desc:
                    stmt = stmt.order_by(col.desc())
                else:
                    stmt = stmt.order_by(col.asc())
        
        # Add LIMIT
        if limit:
            stmt = stmt.limit(limit)
        
        # Add FOR UPDATE SKIP LOCKED (MySQL-specific)
        if for_update:
            if skip_locked:
                stmt = stmt.with_for_update(skip_locked=True)
            else:
                stmt = stmt.with_for_update()
        
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            rows = result.fetchall()
            
            # Convert to list of dicts
            if rows:
                column_names = result.keys()
                return [dict(zip(column_names, row)) for row in rows]
            return []
    
    def _execute_update(
        self,
        table: Table,
        values: Dict[str, Any],
        where: Optional[Dict[str, Any]]
    ) -> int:
        """Execute UPDATE query"""
        # Handle special datetime fields that need UTC now
        # Pattern: '__set_<column_name>__': True
        processed_values = {}
        for key, value in values.items():
            if isinstance(key, str) and key.startswith('__set_') and key.endswith('__') and value is True:
                # Extract column name from pattern '__set_<column_name>__'
                column_name = key[6:-2]  # Remove '__set_' and '__'
                if column_name in table.c:
                    # Use string key, SQLAlchemy will handle Column object as value
                    processed_values[column_name] = func.utc_timestamp()
            elif not (isinstance(key, str) and key.startswith('__set_') and key.endswith('__')):
                # Regular value - use column name as string key
                if isinstance(key, str) and key in table.c:
                    processed_values[key] = value
                elif isinstance(key, str):
                    # Key is a string but not in table - skip it
                    logger.warning(f"Column '{key}' not found in table '{table.name}', skipping")
                else:
                    # Non-string key - convert to string if it's a Column object
                    if hasattr(key, 'name'):
                        processed_values[key.name] = value
                    else:
                        logger.warning(f"Invalid key type for update: {type(key)}, skipping")
        
        stmt = update(table).values(**processed_values)
        
        # Add WHERE clause
        where_clause = self._build_where_clause(table, where)
        if where_clause is not None:
            stmt = stmt.where(where_clause)
        
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            conn.commit()
            return result.rowcount
    
    def _execute_delete(
        self,
        table: Table,
        where: Optional[Dict[str, Any]],
        limit: Optional[int]
    ) -> int:
        """Execute DELETE query"""
        stmt = delete(table)
        
        # Add WHERE clause
        where_clause = self._build_where_clause(table, where)
        if where_clause is not None:
            stmt = stmt.where(where_clause)
        
        # Add LIMIT (MySQL specific).
        # Skip for SQLAlchemy Delete if limit is not supported by dialect.
        if limit:
            try:
                stmt = stmt.limit(limit)
            except AttributeError:
                pass
        
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            conn.commit()
            return result.rowcount
    
    def _execute_desc(self, table_name: str) -> Dict[str, Any]:
        """Execute DESC table query"""
        inspector = inspect(self.engine)
        columns = inspector.get_columns(table_name)
        
        return {
            'table_name': table_name,
            'columns': [
                {
                    'name': col['name'],
                    'type': str(col['type']),
                    'nullable': col['nullable'],
                    'default': col.get('default'),
                    'primary_key': col.get('primary_key', False)
                }
                for col in columns
            ]
        }
    
    def _execute_show_create(self, table_name: str) -> Dict[str, str]:
        """Execute SHOW CREATE TABLE query"""
        with self.engine.connect() as conn:
            result = conn.execute(text(f"SHOW CREATE TABLE `{table_name}`"))
            row = result.fetchone()
            if row:
                return {
                    'table': row[0],
                    'create_table': row[1]
                }
            return {}


# Global query builder instance
_query_builder: Optional[QueryBuilder] = None


def get_query_builder() -> QueryBuilder:
    """Get or create global query builder instance"""
    global _query_builder
    if _query_builder is None:
        _query_builder = QueryBuilder()
    return _query_builder
