"""
Three-tier Banking Transfer System — Bank Application Server (BAS)

Main application layer that authenticates users, issues/validates session tokens, checks permissions,
validates transfer requests, calculates fees using the tier/cap rules, and coordinates transfer processing.
This server is the only component that communicates with the BDB.

Author: Abinayan Krishnamoorthy
"""

import time
import uuid
import hashlib
import secrets
import threading
import os
from decimal import Decimal

import Pyro5.api
import Pyro5.errors

from common import money, compute_fee

TOKEN_TTL_SECONDS = 20 * 60

NS_HOST = os.getenv("NS_HOST", "localhost")
NS_PORT = int(os.getenv("NS_PORT", "9090"))

NS_TIMEOUT = float(os.getenv("NS_TIMEOUT", "3"))
RPC_TIMEOUT = float(os.getenv("RPC_TIMEOUT", "5"))


def pbkdf2_hash(password: str, salt_hex: str) -> str:
    salt = bytes.fromhex(salt_hex)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return dk.hex()


@Pyro5.api.expose
class BankAppServer:
    def __init__(self, bdb_uri: str):
        self.bdb_uri = bdb_uri

        # token -> {user_id, username, exp}
        self.sessions: dict[str, dict[str, object]] = {}
        self.lock = threading.Lock()

        self._stop_settlement = False
        threading.Thread(target=self._settlement_worker, daemon=True).start()

    def _validate_session(self, token: str):
        with self.lock:
            session = self.sessions.get(token)

        if not session:
            return None

        if int(time.time()) > int(session["exp"]):
            with self.lock:
                self.sessions.pop(token, None)
            return None

        return session

    # login
    def login(self, username: str, password: str):
        username = (username or "").strip()
        if not username:
            return {"ok": False, "error": "Invalid credentials"}

        with Pyro5.api.Proxy(self.bdb_uri) as bdb:
            bdb._pyroTimeout = RPC_TIMEOUT

            user = bdb.get_user_by_username(username)
            if not user:
                bdb.insert_audit("LOGIN_FAIL", f"username={username} reason=user_not_found")
                return {"ok": False, "error": "Invalid credentials"}

            computed_hash = pbkdf2_hash(password, user["salt_hex"])
            if not secrets.compare_digest(computed_hash, user["pw_hash_hex"]):
                bdb.insert_audit("LOGIN_FAIL", f"username={username} reason=incorrect_password")
                return {"ok": False, "error": "Invalid credentials"}

            token = uuid.uuid4().hex
            expires_at = int(time.time()) + TOKEN_TTL_SECONDS

            with self.lock:
                self.sessions[token] = {
                    "user_id": user["user_id"],
                    "username": username,
                    "exp": expires_at,
                }

            bdb.insert_audit("LOGIN_SUCCESS", f"username={username}")
            return {"ok": True, "token": token, "expires_at": expires_at}

    # balance query
    def get_balance(self, token: str):
        session = self._validate_session(token)
        if not session:
            return {"ok": False, "error": "Unauthorized or session expired"}

        with Pyro5.api.Proxy(self.bdb_uri) as bdb:
            bdb._pyroTimeout = RPC_TIMEOUT

            account = bdb.get_account_for_user(session["user_id"])
            if not account:
                return {"ok": False, "error": "Account not found"}

            return {
                "ok": True,
                "account_id": account["account_id"],
                "balance": account["balance"],
            }

    # submit transfer
    def submit_transfer(
        self,
        token: str,
        to_account: str,
        amount_str: str,
        reference: str | None,
        request_id: str,
    ):
        session = self._validate_session(token)
        if not session:
            return {"ok": False, "error": "Unauthorized or session expired"}

        to_account = (to_account or "").strip()
        if not to_account:
            return {"ok": False, "error": "Recipient account is required"}

        try:
            amount = money(Decimal(amount_str))
        except Exception:
            return {"ok": False, "error": "Invalid amount format"}

        if amount <= Decimal("0.00"):
            return {"ok": False, "error": "Amount must be greater than zero"}

        request_id = (request_id or "").strip()
        if len(request_id) < 8:
            return {"ok": False, "error": "Valid request_id is required"}

        with Pyro5.api.Proxy(self.bdb_uri) as bdb:
            bdb._pyroTimeout = RPC_TIMEOUT

            sender_account = bdb.get_account_for_user(session["user_id"])
            if not sender_account:
                return {"ok": False, "error": "Sender account not found"}

            from_account = sender_account["account_id"]
            if to_account == from_account:
                return {"ok": False, "error": "Cannot transfer to your own account"}

            fee = compute_fee(amount)

            # Invalid recipient: still store a FAILED record so the user can query it later
            if not bdb.account_exists(to_account):
                transfer_id = uuid.uuid4().hex
                result = bdb.create_transfer(
                    transfer_id=transfer_id,
                    request_id=request_id,
                    user_id=session["user_id"],
                    from_account=from_account,
                    to_account=to_account,
                    amount=str(amount),
                    fee=str(fee),
                    reference=reference,
                    status="FAILED",
                    fail_reason="Invalid recipient",
                )
                bdb.insert_audit(
                    "TRANSFER_REJECTED",
                    f"user={session['username']} from={from_account} to={to_account} amount={amount}",
                )
                return {
                    "ok": True,
                    "transfer_id": result["transfer_id"],
                    "status": result["status"],
                    "fee": result["fee"],
                    "replay": result["replay"],
                    "note": "Transfer failed: Invalid recipient",
                }

            transfer_id = uuid.uuid4().hex
            result = bdb.create_transfer(
                transfer_id=transfer_id,
                request_id=request_id,
                user_id=session["user_id"],
                from_account=from_account,
                to_account=to_account,
                amount=str(amount),
                fee=str(fee),
                reference=reference,
                status="PENDING",
                fail_reason=None,
            )

            bdb.insert_audit(
                "TRANSFER_CREATED",
                f"user={session['username']} transfer={result['transfer_id']} from={from_account} to={to_account} amount={amount} fee={fee}",
            )

            return {
                "ok": True,
                "transfer_id": result["transfer_id"],
                "status": result["status"],
                "fee": result["fee"],
                "replay": result["replay"],
            }

    # transfer status
    def get_transfer_status(self, token: str, transfer_id: str):
        session = self._validate_session(token)
        if not session:
            return {"ok": False, "error": "Unauthorized or session expired"}

        transfer_id = (transfer_id or "").strip()
        if not transfer_id:
            return {"ok": False, "error": "Transfer not found"}

        with Pyro5.api.Proxy(self.bdb_uri) as bdb:
            bdb._pyroTimeout = RPC_TIMEOUT

            transfer = bdb.get_transfer(transfer_id)
            if not transfer:
                return {"ok": False, "error": "Transfer not found"}

            if transfer["user_id"] != session["user_id"]:
                return {"ok": False, "error": "Access denied"}

            return {"ok": True, "transfer": transfer}

    # settlement worker
    def _settlement_worker(self):
        bdb = Pyro5.api.Proxy(self.bdb_uri)
        bdb._pyroTimeout = RPC_TIMEOUT

        while not self._stop_settlement:
            try:
                pending = bdb.list_pending_transfers(limit=10)
                for tid in pending:
                    bdb.settle_transfer_atomic(tid)

                time.sleep(1.0)

            except (Pyro5.errors.TimeoutError, Pyro5.errors.PyroError, OSError):
                try:
                    bdb._pyroRelease()
                except Exception:
                    pass
                bdb = Pyro5.api.Proxy(self.bdb_uri)
                bdb._pyroTimeout = RPC_TIMEOUT
                time.sleep(1.0)

            except Exception as e:
                try:
                    bdb.insert_audit("SETTLEMENT_WORKER_ERROR", str(e))
                except Exception:
                    pass
                time.sleep(5.0)


def main():
    try:
        ns = Pyro5.api.locate_ns(host=NS_HOST, port=NS_PORT)
        ns._pyroTimeout = NS_TIMEOUT
    except Exception as e:
        print(f"[BAS] Can't reach name server at {NS_HOST}:{NS_PORT}")
        print("Details:", e)
        return

    try:
        ns._pyroTimeout = NS_TIMEOUT  # applies to lookup call
        bdb_uri = ns.lookup("bdb.server")
    except Exception as e:
        print("[BAS] Can't find bdb.server (start bdb_server.py first)")
        print("Details:", e)
        return

    daemon = Pyro5.api.Daemon()
    app_server = BankAppServer(bdb_uri)
    uri = daemon.register(app_server)

    try:
        ns._pyroTimeout = NS_TIMEOUT  # applies to register call
        ns.register("bas.server", uri)
    except Exception as e:
        print("[BAS] Couldn't register bas.server in the name server")
        print("Details:", e)
        return

    print("[BAS] Registered as bas.server")
    daemon.requestLoop()


if __name__ == "__main__":
    main()
