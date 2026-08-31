from sqlalchemy import text

from app.db import engine

NEW_COLUMNS = {
    "industry": "ALTER TABLE projects ADD COLUMN industry VARCHAR(255) NULL",
    "call_consent": "ALTER TABLE projects ADD COLUMN call_consent BOOLEAN NOT NULL DEFAULT FALSE",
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
