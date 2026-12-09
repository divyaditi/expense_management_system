import asyncio
import json
import os
import sys
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import jwt.api_jwt
from argon2 import PasswordHasher, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError
from argon2.low_level import Type
from fastapi import FastAPI
from sqlalchemy import URL, create_engine, text

from api import access, identity_service
from api.config import Settings
from api.db import Database
from api.email_adapter import ManagedEmailAdapter, get_email_adapter
from api.main import create_app as create_expense_app

e2e = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(e2e.parent / "backend" / "tests"))
from test_identity_links import _create_sqlite_schema

seed = json.loads((e2e / "fixtures/feat-001-account-and-admin-management.seed.json").read_text())
fixture = seed["test_harness"]
passwords = fixture["test_only_passwords"]
credentials = fixture["test_only_link_credentials"]
hasher = PasswordHasher()


def naive(value):
    return datetime.fromisoformat(value).replace(tzinfo=None) if value else None


def create_app():
    origin = os.environ["E2E_IDENTITY_ORIGIN"]
    runtime = e2e / ".tmp"
    schema_path = runtime / "identity.db"
    schema_path.unlink(missing_ok=True)
    engine = create_engine(URL.create("sqlite", database=str(schema_path)), hide_parameters=True)
    _create_sqlite_schema(engine)
    database = Database(engine, finance_writes_enabled=False)
    now = datetime.fromisoformat(fixture["clock"]["now"])
    mail = []
    mail_status = 202
    mail_release = asyncio.Event()
    mail_release.set()

    class ControlledDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    access.datetime = identity_service.datetime = jwt.api_jwt.datetime = ControlledDateTime
    settings = Settings(identity={
        "origin": origin,
        "signing_key": token_urlsafe(32),
        "session_ttl_seconds": seed["fixture_records"]["direct-denials"]["test_harness"]["expired_owner"]["session_ttl_seconds"],
        "email": {
            "endpoint": "https://mail.example.test/send",
            "api_key": token_urlsafe(32),
            "verified_sender": "fixture@example.test",
            "timeout_seconds": 12,
            "reset_database_timeout_seconds": 2,
            "invitation_ttl_seconds": 900,
            "reset_ttl_seconds": 900,
            "minimum_password_length": 16,
        },
    })
    app = create_expense_app(settings, frontend_dist=runtime / "identity-dist")
    controls = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/__identity_e2e", controls)

    async def provider(request):
        mail.append(json.loads(request.content))
        await mail_release.wait()
        return httpx.Response(mail_status)

    adapter = ManagedEmailAdapter(settings.identity.email, origin, transport=httpx.MockTransport(provider))
    app.dependency_overrides[access.get_database] = lambda: database
    app.dependency_overrides[get_email_adapter] = lambda: adapter

    @controls.post("/seed")
    def reset_state(fac: str, provision_owner: bool = False, omit_pending_reset: bool = False):
        nonlocal now, mail_status
        now = datetime.fromisoformat(fixture["clock"]["now"])
        mail.clear()
        mail_status = 202
        mail_release.set()
        refs = set(seed["scenarios"][fac])
        if omit_pending_reset:
            refs.discard("reset-pending")
        if provision_owner and "account-owner" in seed["scenarios"]["FAC-001"]:
            refs.add("account-owner")
        records = [seed["fixture_records"][ref] for ref in sorted(refs)]
        with engine.begin() as connection:
            for table in ("identity_session", "identity_link", "identity_account"):
                connection.exec_driver_sql(f"DELETE FROM {table}")
            for record in records:
                if "account" not in record:
                    continue
                account = record["account"]
                harness = record.get("test_harness", {})
                email = account.get("email") or harness["email"]
                password = passwords.get(harness.get("password_ref"))
                connection.execute(text(
                    "INSERT INTO identity_account (id, email, name, role, status, password_hash) "
                    "VALUES (:id, :email, :name, :role, :status, :password_hash)"
                ), {**account, "email": email.encode(), "status": account.get("status") or harness["status"],
                    "password_hash": hasher.hash(password) if password else None})
            for record in records:
                harness = record.get("test_harness", {})
                if "credential_ref" not in harness:
                    continue
                account = seed["fixture_records"][harness["account_ref"]]["account"]
                connection.execute(text(
                    "INSERT INTO identity_link (id, account_id, purpose, verifier, expires_at, used_at) "
                    "VALUES (:id, :account_id, :purpose, :verifier, :expires_at, :used_at)"
                ), {"id": uuid4().hex, "account_id": account["id"], "purpose": harness["purpose"],
                    "verifier": sha256(credentials[harness["credential_ref"]].encode()).digest(),
                    "expires_at": naive(harness["expires_at"]), "used_at": naive(harness["used_at"])})
        return {"seeded": True}

    @controls.post("/clock")
    def set_clock(at: str):
        nonlocal now
        now = datetime.fromisoformat(at)
        return {"controlled": True}

    @controls.post("/mail")
    async def set_mail(status: int = 202, hold: bool = False):
        nonlocal mail_status
        mail_status = status
        if hold:
            mail_release.clear()
        else:
            mail_release.set()
        return {"controlled": True}

    @controls.get("/mail")
    async def captured_mail():
        return [{"to": entry["to"], "template": entry["template"], "link": entry["link"]} for entry in mail]

    @controls.get("/evidence")
    def account_evidence(email: str, password_ref: str | None = None):
        with engine.connect() as connection:
            row = connection.execute(text(
                "SELECT status, password_hash FROM identity_account WHERE email = :email"
            ), {"email": email.encode()}).mappings().one_or_none()
            stored_links = connection.execute(text("SELECT purpose, verifier FROM identity_link")).all()
        if password_ref is None:
            return {"status": row["status"] if row else None, "has_password": bool(row and row["password_hash"])}

        password_hash = row["password_hash"] if row else None
        try:
            parameters = extract_parameters(password_hash)
            adaptive = parameters.type is Type.ID and parameters.salt_len >= 16 and hasher.verify(password_hash, passwords[password_ref])
        except (TypeError, ValueError, AttributeError, InvalidHashError, VerificationError):
            adaptive = False
        issued_checks = []
        for entry in mail:
            credential = parse_qs(urlsplit(entry["link"]).fragment)["credential"][0]
            digest = sha256(credential.encode()).digest()
            issued_checks.append((entry["template"], (entry["template"], digest) in stored_links))
        return {
            "salted_adaptive_password": adaptive,
            "invitation_verifier": ("invitation", True) in issued_checks,
            "recovery_verifier": ("password_reset", True) in issued_checks,
            "no_plaintext_links": all(isinstance(verifier, bytes) and len(verifier) == 32 for _, verifier in stored_links),
        }

    @controls.get("/sessions")
    def account_session_evidence(account_id: str):
        with engine.connect() as connection:
            rows = connection.execute(text(
                "SELECT invalidated_at FROM identity_session WHERE account_id = :account_id"
            ), {"account_id": account_id}).all()
        return {"total": len(rows), "invalidated": sum(row.invalidated_at is not None for row in rows)}

    @controls.get("/staff-record")
    def staff_record(account_id: str):
        with engine.connect() as connection:
            row = connection.execute(text(
                "SELECT id, name, email, role, status FROM identity_account WHERE id = :account_id"
            ), {"account_id": account_id}).mappings().one()
        return {**row, "email": row["email"].decode()}

    return app
