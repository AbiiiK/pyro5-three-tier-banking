# Three-Tier Banking Transfer System (Python + Pyro5)

A small distributed banking transfer system built on a three-tier architecture. It uses
[Pyro5](https://pyro5.readthedocs.io/) for remote calls and SQLite for storage.

| Tier | Component | Responsibility |
|------|-----------|----------------|
| Client | `bc_client.py` | Command-line client: log in, view balance, submit transfers, check transfer status |
| Application | `bas_server.py` | Authentication (PBKDF2 + session tokens), validation, fee calculation, transfer state transitions, background settlement worker |
| Data | `bdb_server.py` | Owns the SQLite database: users, accounts, transfers, audit log |

The client never touches the database. Only the application server talks to the data tier.

## Requirements

- Python 3.x
- Pyro5 (`pip install -r requirements.txt`)

## Project files

| File | Purpose |
|------|---------|
| `bc_client.py` | Banking client (CLI) |
| `bas_server.py` | Bank application server |
| `bdb_server.py` | Bank database server |
| `common.py` | Decimal money rounding and fee calculation |
| `init_db.py` | Creates and seeds `bank.db` |
| `export_db_csv.py` | Exports all tables to `database_exports/*.csv` |

`bank.db` and `database_exports/` are generated locally and are not committed.

## Running on one machine

Open five terminals in the project folder:

```bash
pyro5-ns                 # 1. Pyro name server
python init_db.py        # 2. create the database (once)
python bdb_server.py     # 3. database server
python bas_server.py     # 4. application server
python bc_client.py      # 5. client
```

### Demo accounts (local testing only)

| Username | Password | Account |
|----------|----------|---------|
| `alice` | `alice123` | ACC1001 |
| `bob` | `bob123` | ACC1002 |
| `test` | `test123` | ACC1999 (high balance for large-transfer testing) |

These accounts are fake and exist only in the local database that `init_db.py` creates.

## Configuration

Optional environment variables:

| Variable | Default | Meaning |
|----------|---------|---------|
| `NS_HOST` | `localhost` | Name server host |
| `NS_PORT` | `9090` | Name server port |
| `NS_TIMEOUT` | `3` | Name server lookup timeout (s) |
| `RPC_TIMEOUT` | `5` | Remote call timeout (s) |

To run across two machines, start the name server, `init_db.py`, `bdb_server.py` and `bas_server.py`
on the server machine. Then set `NS_HOST` to that machine's IP on the client machine and run `bc_client.py`.
Firewalls must allow the chosen ports.

## Client menu

1. **Login**: returns a session token used by all later calls
2. **View balance**
3. **Submit transfer**: recipient account, amount, optional reference. Returns a transfer ID, status (PENDING/FAILED) and fee.
4. **Check transfer status**: PENDING / COMPLETED / FAILED, with amounts, fee, timestamps and any failure reason
5. **Exit**

## Design notes

- **Validation:** recipient format, positive amount, no self-transfers, and a required request ID.
- **Fees:** tiered rates with per-transfer caps, rounded to 2 decimal places using `Decimal`.
- **Idempotency:** `request_id` is unique, so a repeated request returns the original transfer.
- **Asynchronous settlement:** valid transfers are stored as PENDING and settled by a background worker in the application server.
- **Atomicity:** settlement runs inside a single SQLite transaction, so balance updates and the status change commit together.
- **Audit log:** logins and transfer actions are recorded in an audit table.

## Author

Abinayan Krishnamoorthy
