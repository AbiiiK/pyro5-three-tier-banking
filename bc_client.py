"""
Three-tier Banking Transfer System — Banking Client (BC)

Menu-driven CLI used by a customer to log in, view balance, submit a transfer (with optional reference),
and check transfer status using a transfer ID. The client talks only to the BAS via Pyro5.

Author: Abinayan Krishnamoorthy
"""

import uuid
import time
import os

import Pyro5.api
import Pyro5.errors

NS_HOST = os.getenv("NS_HOST", "localhost")
NS_PORT = int(os.getenv("NS_PORT", "9090"))

# Timeouts (seconds)
NS_TIMEOUT = float(os.getenv("NS_TIMEOUT", "3"))
RPC_TIMEOUT = float(os.getenv("RPC_TIMEOUT", "5"))


def main():
    print("Banking Client")

    # Connect to the name server first so we can find bas.server
    try:
        ns = Pyro5.api.locate_ns(host=NS_HOST, port=NS_PORT)
        ns._pyroTimeout = NS_TIMEOUT
    except Exception as e:
        print(f"Can't reach name server at {NS_HOST}:{NS_PORT}")
        print("Details:", e)
        return

    # Look up BAS and create a proxy (client never talks to the DB server directly)
    try:
        bas_uri = ns.lookup("bas.server")
        bas = Pyro5.api.Proxy(bas_uri)
        bas._pyroTimeout = RPC_TIMEOUT
    except Exception as e:
        print("Can't connect to application server (bas.server)")
        print("Details:", e)
        return

    token = None

    while True:
        print("BANKING CLIENT - MAIN MENU")
        print("=" * 50)
        print("1. Login")
        print("2. View Account Balance")
        print("3. Submit Transfer")
        print("4. Check Transfer Status")
        print("5. Exit")
        print("-" * 50)

        try:
            choice = input("Enter your choice (1-5): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if choice == "1":
            username = input("Username: ").strip()
            password = input("Password: ").strip()

            try:
                result = bas.login(username, password)
            except Pyro5.errors.TimeoutError:
                print("Login timed out.")
                continue
            except Pyro5.errors.PyroError as e:
                print("Login failed due to a remote error.")
                print("Details:", e)
                continue

            if result.get("ok"):
                token = result["token"]
                print("Login successful.")
                print("Expires:", time.ctime(result["expires_at"]))
            else:
                print("Login failed:", result.get("error", "Unknown error"))

        elif choice == "2":
            if not token:
                print("Please login first.")
                continue

            try:
                result = bas.get_balance(token)
            except Pyro5.errors.TimeoutError:
                print("Balance request timed out.")
                token = None
                continue
            except Pyro5.errors.PyroError as e:
                print("Balance request failed due to a remote error.")
                print("Details:", e)
                token = None
                continue

            if result.get("ok"):
                print("Account:", result["account_id"])
                print("Balance: $", result["balance"])
            else:
                print("Error:", result.get("error", "Unknown error"))

        elif choice == "3":
            if not token:
                print("Please login first.")
                continue

            recipient = input("Recipient Account ID (e.g., ACC1002): ").strip()
            amount = input("Amount: $").strip()
            reference = input("Reference (optional): ").strip() or None

            # request_id lets the server treat retries safely (same request won't create duplicates)
            request_id = uuid.uuid4().hex

            try:
                result = bas.submit_transfer(token, recipient, amount, reference, request_id)
            except Pyro5.errors.TimeoutError:
                print("Transfer request timed out.")
                continue
            except Pyro5.errors.PyroError as e:
                print("Transfer request failed due to a remote error.")
                print("Details:", e)
                continue

            if result.get("ok"):
                print("Transfer submitted.")
                print("Transfer ID:", result["transfer_id"])
                print("Status:", result["status"])
                print("Fee: $", result["fee"])
                if result.get("note"):
                    print(result["note"])
                if result.get("replay"):
                    print("Note: duplicate request_id (previous result returned).")
                if result.get("status") == "PENDING":
                    print("Use option 4 to check if it completed or failed.")
            else:
                print("Transfer failed:", result.get("error", "Unknown error"))

        elif choice == "4":
            if not token:
                print("Please login first.")
                continue

            transfer_id = input("Enter Transfer ID: ").strip()

            try:
                result = bas.get_transfer_status(token, transfer_id)
            except Pyro5.errors.TimeoutError:
                print("Status request timed out.")
                continue
            except Pyro5.errors.PyroError as e:
                print("Status request failed due to a remote error.")
                print("Details:", e)
                continue

            if result.get("ok"):
                t = result["transfer"]
                print("ID:", t["transfer_id"])
                print("Status:", t["status"])
                print("From:", t["from_account"])
                print("To:", t["to_account"])
                print("Amount: $", t["amount"])
                print("Fee: $", t["fee"])
                if t.get("reference"):
                    print("Reference:", t["reference"])
                if t.get("fail_reason"):
                    print("Failure reason:", t["fail_reason"])
                print("Created:", time.ctime(t["created_at"]))
                print("Updated:", time.ctime(t["updated_at"]))
            else:
                print("Error:", result.get("error", "Unknown error"))

        elif choice == "5":
            print("Goodbye.")
            break

        else:
            print("Invalid choice.")

        try:
            input("\nPress Enter to continue...")
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break


if __name__ == "__main__":
    main()
