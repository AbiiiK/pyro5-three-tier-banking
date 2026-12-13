"""
Three-tier Banking Transfer System — Database Initialisation Script

Creates the SQLite database schema and seeds mock users/accounts and starting balances for testing.
Run this once before starting the BDB/BAS servers (or when resetting the database).

Author: Abinayan Krishnamoorthy
"""

import sqlite3
import os
import hashlib
import secrets

DB_PATH = "bank.db"


def pbkdf2_hash(password: str, salt_hex: str) -> str:
    # Store hashed passwords only (PBKDF2-HMAC-SHA256)
    salt = bytes.fromhex(salt_hex)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return dk.hex()


def main():
    # This creates a fresh database. If you need a reset, delete bank.db and run again.
    if os.path.exists(DB_PATH):
        print("bank.db already exists. Delete it to re-initialize.")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys=ON;")

    # Basic schema: users/accounts plus transfers + audit_log for traceability
    conn.executescript(
        """
        CREATE TABLE users (
            user_id     INTEGER PRIMARY KEY AUTOINCREMENT,
            username    TEXT NOT NULL UNIQUE,
            salt_hex    TEXT NOT NULL,
            pw_hash_hex TEXT NOT NULL
        );

        CREATE TABLE accounts (
            account_id  TEXT PRIMARY KEY,
            user_id     INTEGER NOT NULL,
            balance     TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        );

        CREATE TABLE transfers (
            transfer_id  TEXT PRIMARY KEY,
            request_id   TEXT NOT NULL UNIQUE,
            user_id      INTEGER NOT NULL,
            from_account TEXT NOT NULL,
            to_account   TEXT NOT NULL,
            amount       TEXT NOT NULL,
            fee          TEXT NOT NULL,
            reference    TEXT,
            status       TEXT NOT NULL,
            fail_reason  TEXT,
            created_at   INTEGER NOT NULL,
            updated_at   INTEGER NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        );

        CREATE TABLE audit_log (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            ts         INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            details    TEXT NOT NULL
        );
        """
    )

    # Small set of users so testing transfers is quick
    seed_users = [
        ("alice", "alice123", "ACC1001", "50000.00"),
        ("bob", "bob123", "ACC1002", "20000.00"),
        ("test", "test123", "ACC1999", "5000000.00"),
    ]

    for username, password, account_id, balance in seed_users:
        salt_hex = secrets.token_hex(16)
        pw_hash = pbkdf2_hash(password, salt_hex)

        cur = conn.cursor()
        cur.execute(
            "INSERT INTO users(username, salt_hex, pw_hash_hex) VALUES (?, ?, ?)",
            (username, salt_hex, pw_hash),
        )
        user_id = cur.lastrowid

        cur.execute(
            "INSERT INTO accounts(account_id, user_id, balance) VALUES (?, ?, ?)",
            (account_id, user_id, balance),
        )

    conn.commit()
    conn.close()
    print("Database created and sample users inserted.")


if __name__ == "__main__":
    main()
