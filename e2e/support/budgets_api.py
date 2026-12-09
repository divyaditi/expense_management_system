import json
import os
import sys
from contextlib import asynccontextmanager, contextmanager, ExitStack
from datetime import datetime, timezone
from pathlib import Path
from secrets import token_urlsafe
from threading import Event
from uuid import uuid4

import httpx
from argon2 import PasswordHasher
from fastapi import FastAPI, HTTPException
from sqlalchemy import event, text

from api import access, budget_service, finance, identity
from api.config import Settings
from api.db import Database
from api.email_adapter import DeliveryOutcome, ManagedEmailAdapter, get_email_adapter
from api.main import create_app as create_expense_app

e2e = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(e2e.parent / "backend" / "tests"))
from conftest import SQLiteRecordDatabase, mysql_identity_engine, sqlite_record_engine
from test_thresholds_concurrency import _await_month_lock_wait

seed = json.loads((e2e / "fixtures/feat-004-budgets-and-alerts.seed.json").read_text())
fixture = seed["test_harness"]


def create_app():
    runtime = e2e / ".tmp"
    origin = os.environ["E2E_BUDGETS_ORIGIN"]
    mysql_url = os.environ.get("E2E_BUDGETS_MYSQL_URL")
    settings = Settings(identity={
        "origin": origin, "signing_key": token_urlsafe(32), "session_ttl_seconds": 3600,
        "email": {"endpoint": "https://mail.example.test/send", "api_key": token_urlsafe(32),
                  "verified_sender": "fixture@example.test", "timeout_seconds": 2,
                  "invitation_ttl_seconds": 900, "reset_ttl_seconds": 900, "minimum_password_length": 16},
    }, finance=fixture["finance"])
    app = create_expense_app(settings, frontend_dist=runtime / "budgets-dist")
    controls = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/__budgets_e2e", controls)
    resources = ExitStack()
    now = datetime.fromisoformat(fixture["clock"]["may_start"])
    password = token_urlsafe(32)
    password_hash = PasswordHasher().hash(password)
    attempts = []
    mailbox = []
    staged_warnings = []
    locked, release = Event(), Event()
    engine = database = None

    class ReportingClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    identity.datetime = ReportingClock
    finance.utc_now = budget_service.utc_now = lambda: now.astimezone(timezone.utc).replace(tzinfo=None)
    app.dependency_overrides[access.get_database] = lambda: database

    async def provider(request):
        mailbox.append(json.loads(request.content))
        return httpx.Response(202)

    class ObservedEmail(ManagedEmailAdapter):
        async def send(self, purpose, recipient, credential):
            attempts.append(purpose)
            return await super().send(purpose, recipient, credential)

    adapter = ObservedEmail(settings.identity.email, origin, transport=httpx.MockTransport(provider))
    app.dependency_overrides[get_email_adapter] = lambda: adapter
    application_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(server):
        async with application_lifespan(server):
            try:
                yield
            finally:
                release.set()
                resources.close()

    app.router.lifespan_context = lifespan

    @controls.get('/capabilities')
    def capabilities():
        return {"mysql": bool(mysql_url)}

    @controls.post('/seed')
    def reset(fac: str, scenario: str, clock: str):
        nonlocal engine, database, now
        release.set()
        resources.close()
        if mysql_url:
            os.environ["EXPENSE_TEST_MYSQL_URL"] = mysql_url
            engine = resources.enter_context(contextmanager(mysql_identity_engine.__wrapped__)())
            database = Database(engine, finance_writes_enabled=True)
        else:
            sqlite_path = runtime / "budgets"
            sqlite_path.mkdir(exist_ok=True)
            (sqlite_path / "records.db").unlink(missing_ok=True)
            engine = resources.enter_context(contextmanager(sqlite_record_engine.__wrapped__)(sqlite_path))
            database = SQLiteRecordDatabase(engine, finance_writes_enabled=True)

        now = datetime.fromisoformat(fixture["clock"][clock])
        attempts.clear()
        mailbox.clear()
        staged_warnings.clear()
        refs = [*fixture["session_refs"], *fixture["common_record_refs"],
                *seed["scenario_setup"][scenario]["initial_record_refs"]]
        if not set(refs) <= set(seed["scenarios"][fac]):
            raise HTTPException(400, "Scenario references are outside the FAC seed map")
        with database.command() as connection:
            if not mysql_url:
                connection.exec_driver_sql("ALTER TABLE identity_account ADD COLUMN password_hash TEXT")
            for ref in refs:
                record = seed["fixture_records"][ref]
                if "account" in record:
                    harness = record["test_harness"]
                    connection.execute(text(
                        "INSERT INTO identity_account (id, email, name, role, status, password_hash) "
                        "VALUES (:id, :email, :name, :role, :status, :password_hash)"
                    ), {**record["account"], "email": harness["email"].encode(),
                        "status": harness["status"], "password_hash": password_hash})
                if "category" in record:
                    connection.execute(text("INSERT INTO finance_category (id, name) VALUES (:id, :name)"),
                                       record["category"])
                if "transaction" in record:
                    deleted = record.get("test_harness", {}).get("deleted_at")
                    connection.execute(text(
                        "INSERT INTO finance_transaction "
                        "(id, type, transaction_date, amount, category_id, description, version, deleted_at) "
                        "VALUES (:id, :type, :transaction_date, :amount, :category_id, :description, :version, :deleted_at)"
                    ), {**record["transaction"], "deleted_at": _timestamp(deleted) if deleted else None})
                for budget in record.get("budgets", []):
                    connection.execute(text(
                        "INSERT INTO finance_budget (id, month_start, category_id, spending_limit) "
                        "VALUES (:id, :month_start, :category_id, :limit)"
                    ), {**budget, "id": uuid4().hex, **_scope(budget)})
                if "notification" in record:
                    alert = record["notification"]
                    connection.execute(text(
                        "INSERT INTO finance_budget_event (id, month_start, category_id, threshold, occurred_at) "
                        "VALUES (:id, :month_start, :category_id, :threshold, :occurred_at)"
                    ), {**alert, **_scope(alert), "occurred_at": _timestamp(alert["occurred_at"])})
        return {"password": password}

    @controls.post('/clock')
    def set_clock(checkpoint: str):
        nonlocal now
        now = datetime.fromisoformat(fixture["clock"][checkpoint])
        return {"controlled": True}

    @controls.get('/mail')
    def mail_counts():
        return {"attempts": len(attempts), "messages": len(mailbox)}

    @controls.post('/mail-control')
    async def mail_control():
        outcome = await adapter.send("password_reset", "control@example.test", token_urlsafe(32))
        return {"accepted": outcome == DeliveryOutcome.ACCEPTED}

    @controls.post('/hold-month')
    def hold_month():
        locked.clear()
        release.clear()

        @event.listens_for(engine, "after_cursor_execute")
        def pause_first(_connection, _cursor, sql, *_args):
            if sql.startswith("INSERT INTO finance_month_lock") and not locked.is_set():
                locked.set()
                if not release.wait(timeout=12):
                    raise RuntimeError("The test did not release the first writer")

        return {"armed": True}

    @controls.get('/month-held')
    def month_held():
        return {"held": locked.wait(5)}

    @controls.get('/month-wait')
    def month_wait():
        return {"waiting": _await_month_lock_wait(engine)}

    @controls.post('/release-month')
    def release_month():
        release.set()
        return {"released": True}

    @controls.post('/fault')
    def fault():
        threshold = fixture["controls"]["event_insert_failure"]["reject_threshold"]
        with database.command() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER budget_e2e_reject_limit BEFORE INSERT ON finance_budget_event "
                f"FOR EACH ROW BEGIN IF NEW.threshold = {threshold} AND NEW.month_start = '2030-05-01' "
                "THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'fixture rejects limit event'; END IF; END"
            )

        @event.listens_for(engine, "after_cursor_execute")
        def observe_staged_warning(_connection, _cursor, sql, _args, context, _many):
            if sql.startswith("INSERT INTO finance_budget_event"):
                for params in context.compiled_parameters:
                    if params.get("threshold") == 80 and str(params.get("month_start")) == "2030-05-01":
                        staged_warnings.append(80)

        return {"armed": True}

    @controls.get('/fault-evidence')
    def fault_evidence():
        return {"staged_warnings": len(staged_warnings)}

    @controls.post('/clear-fault')
    def clear_fault():
        with database.command() as connection:
            connection.exec_driver_sql("DROP TRIGGER budget_e2e_reject_limit")
        return {"cleared": True}

    @controls.get('/audit')
    def audit(transaction_id: str):
        with database.read_snapshot() as connection:
            rows = connection.execute(text(
                "SELECT operation, actor_id, before_snapshot, after_snapshot FROM finance_transaction_audit "
                "WHERE transaction_id = :transaction_id ORDER BY sequence_id"
            ), {"transaction_id": transaction_id}).mappings().all()
        return [{"operation": row["operation"], "actor_id": row["actor_id"],
                 "before": json.loads(row["before_snapshot"]), "after": json.loads(row["after_snapshot"])}
                for row in rows]

    return app


def _timestamp(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _scope(record):
    return {"month_start": record["month"] + "-01", "category_id": record["scope"].partition(":")[2] or None}
