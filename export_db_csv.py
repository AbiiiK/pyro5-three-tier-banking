"""
Three-tier Banking Transfer System — Database Export Script

Exports key database tables (users/accounts/transfers/audit logs) to CSV files for inspection
and testing.

Author: Abinayan Krishnamoorthy
"""

import sqlite3
import csv
import os
from datetime import datetime

DB_PATH = "bank.db"
EXPORT_DIR = "database_exports"


def export_table_to_csv(conn, table_name: str) -> str:
    # Export one table exactly as it is, so it can be inspected or shared for testing
    cur = conn.cursor()
    cur.execute(f"SELECT * FROM {table_name}")

    columns = [d[0] for d in cur.description]
    filename = os.path.join(EXPORT_DIR, f"{table_name}.csv")

    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(cur.fetchall())

    return filename


def main():
    os.makedirs(EXPORT_DIR, exist_ok=True)

    if not os.path.exists(DB_PATH):
        print(f"Error: database '{DB_PATH}' not found. Run init_db.py first.")
        return

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
    tables = [r[0] for r in cur.fetchall()]

    for table in tables:
        try:
            export_table_to_csv(conn, table)
        except Exception as e:
            print(f"Error exporting {table}: {e}")

    conn.close()

    # Small README inside the export folder so it's clear what the files are
    readme_path = os.path.join(EXPORT_DIR, "README.txt")
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write("Database Export - Banking System\n")
        f.write("=" * 40 + "\n")
        f.write(f"Export Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"Database: {DB_PATH}\n\n")
        f.write("Exported tables:\n")
        for t in tables:
            f.write(f"- {t}.csv\n")

    print("Export complete.")


if __name__ == "__main__":
    main()
