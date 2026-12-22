from sqlalchemy import create_engine, MetaData, Table, select, text
from config import Config

# Existing SQLite database
sqlite_engine = create_engine("sqlite:///instance/medirescue.db")

# New PostgreSQL database
postgres_engine = create_engine(Config.SQLALCHEMY_DATABASE_URI)

tables = [
    "doctors",
    "ambulances",
    "users",
    "appointments",
    "bookings"
]

sqlite_metadata = MetaData()
postgres_metadata = MetaData()

sqlite_metadata.reflect(bind=sqlite_engine, only=tables)
postgres_metadata.reflect(bind=postgres_engine, only=tables)

try:
    with sqlite_engine.connect() as source:
        with postgres_engine.begin() as destination:

            for table_name in tables:
                old_table = Table(
                    table_name,
                    sqlite_metadata,
                    autoload_with=sqlite_engine
                )

                new_table = Table(
                    table_name,
                    postgres_metadata,
                    autoload_with=postgres_engine
                )

                rows = source.execute(
                    select(old_table)
                ).mappings().all()

                common_columns = [
                    column.name
                    for column in new_table.columns
                    if column.name in old_table.columns
                ]

                records = [
                    {
                        column: row[column]
                        for column in common_columns
                    }
                    for row in rows
                ]

                if records:
                    destination.execute(
                        new_table.insert(),
                        records
                    )

                print(
                    f"{table_name}: {len(records)} records copied"
                )

            # Reset PostgreSQL ID sequences
            for table_name in tables:
                destination.execute(
                    text(
                        f"""
                        SELECT setval(
                            pg_get_serial_sequence(
                                'public.{table_name}', 'id'
                            ),
                            COALESCE(
                                (SELECT MAX(id)
                                 FROM public."{table_name}"),
                                1
                            ),
                            EXISTS (
                                SELECT 1
                                FROM public."{table_name}"
                            )
                        )
                        """
                    )
                )

    print("\nMigration completed successfully!")

except Exception as error:
    print("\nMigration failed:", error)
    raise

finally:
    sqlite_engine.dispose()
    postgres_engine.dispose()