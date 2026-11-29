"""Check schema readiness without giving normal application startup DDL rights."""
from sqlalchemy import inspect, text


class SchemaNotReadyError(RuntimeError):
    def __init__(self):
        super().__init__(
            "Database schema is not ready. Run release migrations with the migration-owner "
            "account before starting the API and analysis worker."
        )


def require_runtime_schema(bind, metadata):
    with bind.connect() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text("SET TRANSACTION READ ONLY"))
            connection.execute(text("SET LOCAL statement_timeout = '10s'"))
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        if not set(metadata.tables).issubset(tables):
            raise SchemaNotReadyError()
        for table in metadata.sorted_tables:
            columns = {column["name"] for column in inspector.get_columns(table.name)}
            if not set(table.columns.keys()).issubset(columns):
                raise SchemaNotReadyError()

