"""
Add the scoping-answers column to the projects table.

Run once on any database created before this was added:

    python add_discovery_column.py

Safe to run repeatedly - an existing column is skipped, nothing is dropped.

    discovery   the scoping answers the intake chat digs for, as a small JSON
                object: which job costs them most, how many a week, how long it
                takes, who does it, what it costs when it slips, and when they
                want it sorted.

One column rather than six because a live database is a place to make one
change carefully, not six changes hopefully. The keys inside it are pinned down
in app/services/contact_service.py (DISCOVERY_FIELDS), so it behaves as a fixed
set of fields rather than a place to put anything.
"""

from sqlalchemy import text

from app.db import engine

NEW_COLUMNS = {
    "discovery": "ALTER TABLE projects ADD COLUMN discovery JSON NULL",
}

COLUMN_EXISTS_SQL = text("""
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'projects'
      AND column_name = :column_name
""")


def main() -> None:
    with engine.connect() as conn:
        for column_name, add_sql in NEW_COLUMNS.items():
            exists = conn.execute(COLUMN_EXISTS_SQL, {"column_name": column_name}).scalar()

            if exists:
                print(f"projects.{column_name} already exists, skipping.")
                continue

            conn.execute(text(add_sql))
            conn.commit()
            print(f"Added projects.{column_name} column.")


if __name__ == "__main__":
    main()
