"""
Add the current-systems columns to the projects table.

Run once on any database created before these were added:

    python add_current_systems_columns.py

Safe to run repeatedly - existing columns are skipped, nothing is dropped.

    current_software  what the business already runs, as a list
    system_intent     keep / replace / unsure
"""

from sqlalchemy import text

from app.db import engine

NEW_COLUMNS = {
    "current_software": "ALTER TABLE projects ADD COLUMN current_software JSON NULL",
    "system_intent": "ALTER TABLE projects ADD COLUMN system_intent VARCHAR(50) NULL",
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
