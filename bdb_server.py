"""
Three-tier Banking Transfer System — Bank Database Server (BDB)

Database layer that owns the SQLite file and stores users, accounts, balances, transfers, statuses,
and audit logs. Transfer settlement is performed here using a single database transaction so balances
and transfer status updates remain consistent.

Author: Abinayan Krishnamoorthy
"""

import time
import sqlite3
import os
from decimal import Decimal

import Pyro5.api
import Pyro5.errors

from common import money

DB_PATH = "bank.db"

NS_HOST = os.getenv("NS_HOST", "localhost")
NS_PORT = int(os.getenv("NS_PORT", "9090"))

NS_TIMEOUT = float(os.getenv("NS_TIMEOUT", "3"))


@Pyro5.api.expose
class BankDB:
    def _conn(self):
        # New connection per call keeps things simple and avoids shared cursor issues
        conn = sqlite3.connect(DB_PATH, timeout=10)
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    # users
    def get_user_by_username(self, username: str):
        conn = self._conn()
        cur = conn.cursor()
        cur.execute(
            "SELECT user_id, username, salt_hex, pw_hash_hex FROM users WHERE username=?",
            (username,),
        )
        row = cur.fetchone()
        conn.close()

        if not row:
            return None
        return {"user_id": row[0], "username": row[1], "salt_hex": row[2], "pw_hash_hex": row[3]}

    # accounts
    def get_account_for_user(self, user_id: int):
        conn = self._conn()
        cur = conn.cursor()
        cur.execute("SELECT account_id, balance FROM accounts WHERE user_id=?", (user_id,))
        row = cur.fetchone()
        conn.close()

        if not row:
            return None
        return {"account_id": row[0], "balance": row[1]}

    def account_exists(self, account_id: str) -> bool:
        conn = self._conn()
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM accounts WHERE account_id=? LIMIT 1", (account_id,))
        ok = cur.fetchone() is not None
        conn.close()
        return ok

    # transfers
    def create_transfer(
        self,
        transfer_id: str,
        request_id: str,
        user_id: int,
        from_account: str,
        to_account: str,
        amount: str,
        fee: str,
        reference: str | None,
        status: str,
        fail_reason: str | None,
    ):
        now = int(time.time())
        conn = self._conn()
        cur = conn.cursor()

        # If BAS retries the same request_id, return the original record
        cur.execute(
            "SELECT transfer_id, status, fail_reason, amount, fee FROM transfers WHERE request_id=?",
            (request_id,),
        )
        existing = cur.fetchone()
        if existing:
            conn.close()
            return {
                "transfer_id": existing[0],
                "status": existing[1],
                "fail_reason": existing[2],
                "amount": existing[3],
                "fee": existing[4],
                "replay": True,
            }

        cur.execute(
            """
            INSERT INTO transfers(
                transfer_id, request_id, user_id, from_account, to_account,
                amount, fee, reference, status, fail_reason, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transfer_id,
                request_id,
                user_id,
                from_account,
                to_account,
                amount,
                fee,
                reference,
                status,
                fail_reason,
                now,
                now,
            ),
        )

        conn.commit()
        conn.close()
        return {
            "transfer_id": transfer_id,
            "status": status,
            "fail_reason": fail_reason,
            "amount": amount,
            "fee": fee,
            "replay": False,
        }

    def get_transfer(self, transfer_id: str):
        conn = self._conn()
        cur = conn.cursor()
        cur.execute(
            """
            SELECT transfer_id, user_id, from_account, to_account, amount, fee,
                   reference, status, fail_reason, created_at, updated_at
            FROM transfers WHERE transfer_id=?
            """,
            (transfer_id,),
        )
        row = cur.fetchone()
        conn.close()

        if not row:
            return None

        return {
            "transfer_id": row[0],
            "user_id": row[1],
            "from_account": row[2],
            "to_account": row[3],
            "amount": row[4],
            "fee": row[5],
            "reference": row[6],
            "status": row[7],
            "fail_reason": row[8],
            "created_at": row[9],
            "updated_at": row[10],
        }

    def list_pending_transfers(self, limit: int = 20):
        conn = self._conn()
        cur = conn.cursor()
        cur.execute(
            """
            SELECT transfer_id FROM transfers
            WHERE status='PENDING'
            ORDER BY created_at ASC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cur.fetchall()
        conn.close()
        return [r[0] for r in rows]

    # atomic settlement
    def settle_transfer_atomic(self, transfer_id: str):
        now = int(time.time())
        conn = self._conn()
        cur = conn.cursor()

        try:
            # IMMEDIATE transaction makes sure two writers don't settle the same thing at once
            conn.execute("BEGIN IMMEDIATE;")

            cur.execute(
                "SELECT from_account, to_account, amount, fee, status FROM transfers WHERE transfer_id=?",
                (transfer_id,),
            )
            transfer = cur.fetchone()
            if not transfer:
                conn.execute("ROLLBACK;")
                conn.close()
                return {"ok": False, "status": "FAILED", "reason": "Transfer not found"}

            from_acc, to_acc, amount_str, fee_str, status = transfer
            if status != "PENDING":
                conn.execute("COMMIT;")
                conn.close()
                return {"ok": True, "status": status, "reason": "Already processed"}

            cur.execute("SELECT balance FROM accounts WHERE account_id=?", (to_acc,))
            recipient = cur.fetchone()
            if not recipient:
                cur.execute(
                    "UPDATE transfers SET status='FAILED', fail_reason=?, updated_at=? WHERE transfer_id=?",
                    ("Invalid recipient", now, transfer_id),
                )
                conn.execute("COMMIT;")
                conn.close()
                return {"ok": False, "status": "FAILED", "reason": "Invalid recipient"}

            cur.execute("SELECT balance FROM accounts WHERE account_id=?", (from_acc,))
            sender = cur.fetchone()
            if not sender:
                cur.execute(
                    "UPDATE transfers SET status='FAILED', fail_reason=?, updated_at=? WHERE transfer_id=?",
                    ("Sender account missing", now, transfer_id),
                )
                conn.execute("COMMIT;")
                conn.close()
                return {"ok": False, "status": "FAILED", "reason": "Sender account missing"}

            from_balance = money(Decimal(sender[0]))
            to_balance = money(Decimal(recipient[0]))
            amount = money(Decimal(amount_str))
            fee = money(Decimal(fee_str))

            total_debit = money(amount + fee)
            if from_balance < total_debit:
                cur.execute(
                    "UPDATE transfers SET status='FAILED', fail_reason=?, updated_at=? WHERE transfer_id=?",
                    ("Insufficient funds", now, transfer_id),
                )
                conn.execute("COMMIT;")
                conn.close()
                return {"ok": False, "status": "FAILED", "reason": "Insufficient funds"}

            new_from = money(from_balance - total_debit)
            new_to = money(to_balance + amount)

            cur.execute("UPDATE accounts SET balance=? WHERE account_id=?", (str(new_from), from_acc))
            cur.execute("UPDATE accounts SET balance=? WHERE account_id=?", (str(new_to), to_acc))

            cur.execute(
                "UPDATE transfers SET status='COMPLETED', fail_reason=NULL, updated_at=? WHERE transfer_id=?",
                (now, transfer_id),
            )

            cur.execute(
                "INSERT INTO audit_log(ts, event_type, details) VALUES (?, ?, ?)",
                (now, "TRANSFER_COMPLETED", f"transfer={transfer_id} from={from_acc} to={to_acc} amount={amount} fee={fee}"),
            )

            conn.execute("COMMIT;")
            conn.close()
            return {"ok": True, "status": "COMPLETED", "reason": None}

        except Exception as e:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
            conn.close()
            return {"ok": False, "status": "FAILED", "reason": f"Database error: {e}"}

    # audit
    def insert_audit(self, event_type: str, details: str):
        now = int(time.time())
        conn = self._conn()
        cur = conn.cursor()
        cur.execute("INSERT INTO audit_log(ts, event_type, details) VALUES (?, ?, ?)", (now, event_type, details))
        conn.commit()
        conn.close()
        return True


def main():
    daemon = Pyro5.api.Daemon()

    try:
        ns = Pyro5.api.locate_ns(host=NS_HOST, port=NS_PORT)
        ns._pyroTimeout = NS_TIMEOUT
    except Exception as e:
        print(f"[BDB] Can't reach name server at {NS_HOST}:{NS_PORT}")
        print("Details:", e)
        return

    uri = daemon.register(BankDB)

    try:
        ns._pyroTimeout = NS_TIMEOUT  # explicit for this call
        ns.register("bdb.server", uri)
    except Exception as e:
        print("[BDB] Couldn't register bdb.server in the name server")
        print("Details:", e)
        return

    print("[BDB] Registered as bdb.server")
    daemon.requestLoop()


if __name__ == "__main__":
    main()
