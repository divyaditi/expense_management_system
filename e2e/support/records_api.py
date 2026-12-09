import json
import os
import sys
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from pathlib import Path
from secrets import token_urlsafe

from argon2 import PasswordHasher
from fastapi import FastAPI
from sqlalchemy import text

from api import access, finance
from api.config import FinanceSettings, Settings
from api.main import create_app as create_expense_app

e2e = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(e2e.parent / "backend" / "tests"))
from conftest import SQLiteRecordDatabase, sqlite_record_engine

seed = json.loads((e2e / "fixtures/feat-002-transactions-categories-and-audit-history.seed.json").read_text())
fixture = seed["test_harness"]


def create_app():
    runtime = e2e / ".tmp"
    (runtime / "records.db").unlink(missing_ok=True)
    settings = Settings(
        identity={
            "origin": os.environ["E2E_RECORDS_ORIGIN"],
            "signing_key": token_urlsafe(32),
            "session_ttl_seconds": 3600,
        },
        finance=FinanceSettings.model_validate(fixture["non_production_finance"]),
    )
    password = token_urlsafe(32)
    password_hash = PasswordHasher().hash(password)
    now = datetime.fromisoformat(fixture["clock"]["initial_at"]).replace(tzinfo=None)
    finance.utc_now = lambda: now

    app = create_expense_app(settings, frontend_dist=runtime / "records-dist")
    controls = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/__records_e2e", controls)
    engine_fixture = contextmanager(sqlite_record_engine.__wrapped__)
    application_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(server):
        with engine_fixture(runtime) as engine:
            with engine.begin() as connection:
                connection.exec_driver_sql("ALTER TABLE identity_account ADD COLUMN password_hash TEXT")
            database = SQLiteRecordDatabase(engine, finance_writes_enabled=True)
            async with application_lifespan(server):
                server.dependency_overrides[access.get_database] = lambda: database
                yield

    app.router.lifespan_context = lifespan

    @controls.post("/seed")
    def reset_state(fac: str):
        nonlocal now
        now = datetime.fromisoformat(fixture["clock"]["initial_at"]).replace(tzinfo=None)
        refs = set(seed["scenarios"][fac])
        records = seed["fixture_records"]
        database = app.dependency_overrides[access.get_database]()
        with database.command() as connection:
            connection.exec_driver_sql("DROP TRIGGER IF EXISTS reject_audit_write")
            for table in (
                "finance_transaction_audit", "finance_transaction", "finance_month_lock",
                "finance_category", "identity_session", "identity_account",
            ):
                connection.exec_driver_sql(f"DELETE FROM {table}")
            for ref in sorted(refs):
                record = records[ref]
                if "account" in record:
                    harness = record["test_harness"]
                    connection.execute(text(
                        "INSERT INTO identity_account (id, email, name, role, status, password_hash) "
                        "VALUES (:id, :email, :name, :role, :status, :password_hash)"
                    ), {**record["account"], "email": harness["email"].encode(),
                        "status": harness["status"], "password_hash": password_hash})
            for ref in fixture["initial_record_refs"]:
                if ref not in refs:
                    continue
                record = records[ref]
                if "category" in record:
                    connection.execute(text(
                        "INSERT INTO finance_category (id, name) VALUES (:id, :name)"
                    ), record["category"])
                elif "transaction" in record:
                    connection.execute(text(
                        "INSERT INTO finance_transaction "
                        "(id, type, transaction_date, amount, category_id, description, version) "
                        "VALUES (:id, :type, :transaction_date, :amount, :category_id, :description, :version)"
                    ), record["transaction"])
        return {"password": password}

    @controls.post("/audit-clock")
    def set_audit_clock(at: str):
        nonlocal now
        now = datetime.fromisoformat(at).replace(tzinfo=None)
        return {"controlled": True}

    @controls.get("/audit-evidence")
    def audit_evidence():
        database = app.dependency_overrides[access.get_database]()
        with database.read_snapshot() as connection:
            rows = connection.exec_driver_sql(
                "SELECT id, transaction_id, actor_id, actor_name, operation, occurred_at, "
                "before_snapshot, after_snapshot FROM finance_transaction_audit ORDER BY sequence_id"
            ).mappings().all()
        return [
            {**{key: row[key] for key in ("id", "transaction_id", "actor_id", "actor_name", "operation")},
             "occurred_at": datetime.fromisoformat(row["occurred_at"]).isoformat() + "Z",
             "before": json.loads(row["before_snapshot"]),
             "after": json.loads(row["after_snapshot"]) if row["after_snapshot"] else None}
            for row in rows
        ]

    @controls.post("/reject-audit-write")
    def reject_audit_write():
        database = app.dependency_overrides[access.get_database]()
        with database.command() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_audit_write BEFORE INSERT ON finance_transaction_audit "
                "BEGIN SELECT RAISE(ABORT, 'forced audit insert failure'); END"
            )
        return {"armed": True}

    return app
