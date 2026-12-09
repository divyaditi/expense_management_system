"""Exercise managed email delivery without an external provider."""

import asyncio
import json
import logging
from secrets import token_urlsafe
from unittest import TestCase

import httpx
import pytest

from api.config import IdentityEmailSettings
from api.email_adapter import DeliveryOutcome, ManagedEmailAdapter

_check = TestCase()
_origin = "https://expense.invalid"
_endpoint = "https://gateway.example.invalid/send"
_sender = "accounts@example.invalid"
_recipient = "recipient@example.invalid"


@pytest.fixture
def email_gateway():
    """Provide isolated gateway settings and synthetic credentials."""
    key, credential = token_urlsafe(32), token_urlsafe(32)
    settings = IdentityEmailSettings(
        endpoint=_endpoint,
        api_key=key,
        verified_sender=_sender,
        timeout_seconds=0.05,
        invitation_ttl_seconds=300,
        reset_ttl_seconds=300,
        minimum_password_length=16,
    )
    return settings, key, credential


def _check_safe_output(caplog, capsys, outcome, *secrets):
    _check.assertEqual([
        entry.getMessage() for entry in caplog.records
        if entry.name == "uvicorn.error.expense.email"
    ], [f"identity_email_outcome={outcome.value}"])
    captured = capsys.readouterr()
    for secret in (*secrets, _recipient):
        for output in (caplog.text, captured.out, captured.err):
            _check.assertNotIn(secret, output)


@pytest.mark.asyncio
@pytest.mark.parametrize(("reply", "expected"), [
    (202, DeliveryOutcome.ACCEPTED),
    (307, DeliveryOutcome.AMBIGUOUS),
    (429, DeliveryOutcome.FAILED),
    (503, DeliveryOutcome.AMBIGUOUS),
    (httpx.ConnectTimeout, DeliveryOutcome.FAILED),
    (httpx.ReadTimeout, DeliveryOutcome.AMBIGUOUS),
])
async def test_provider_submission_outcomes(
    email_gateway, caplog, capsys, reply, expected,
):
    """FEAT-001 TASK-004 AC-004: classify and sanitize gateway replies."""
    settings, key, credential = email_gateway
    caplog.set_level(logging.INFO)
    requests = []
    sensitive_detail = f"provider detail: {key} {credential} {_recipient}"

    def respond(request):
        requests.append(request)
        if isinstance(reply, int):
            return httpx.Response(
                reply, text=sensitive_detail,
                headers={"Location": "https://redirect.example.invalid/"},
            )
        raise reply(sensitive_detail, request=request)

    adapter = ManagedEmailAdapter(
        settings, _origin, transport=httpx.MockTransport(respond),
    )
    outcome = await adapter.send("invitation", _recipient, credential)
    _check.assertEqual(outcome, expected)
    request, = requests
    _check.assertEqual((request.method, str(request.url)), ("POST", _endpoint))
    _check.assertEqual(request.headers["Authorization"], f"Bearer {key}")
    _check.assertEqual(json.loads(request.content), {
        "from": _sender,
        "to": _recipient,
        "template": "invitation",
        "link": f"{_origin}/accept-invitation#credential={credential}",
    })
    _check_safe_output(caplog, capsys, outcome, key, credential)


@pytest.mark.asyncio
async def test_provider_deadline_cancels_a_stalled_submission(
    email_gateway, caplog, capsys,
):
    """FEAT-001 TASK-004 AC-004: bound a stall without leaking secrets."""
    settings, key, credential = email_gateway
    caplog.set_level(logging.INFO)
    requests = []
    finished = asyncio.Event()
    stalled = asyncio.Event()

    async def no_response(request):
        requests.append(json.loads(request.content))
        try:
            await stalled.wait()
        finally:
            finished.set()

    adapter = ManagedEmailAdapter(
        settings, _origin, transport=httpx.MockTransport(no_response),
    )
    outcome = await asyncio.wait_for(
        adapter.send("password_reset", _recipient, credential), timeout=2,
    )
    _check.assertEqual(outcome, DeliveryOutcome.AMBIGUOUS)
    _check.assertTrue(finished.is_set())
    _check.assertEqual(requests, [{
        "from": _sender,
        "to": _recipient,
        "template": "password_reset",
        "link": f"{_origin}/reset#credential={credential}",
    }])
    _check_safe_output(caplog, capsys, outcome, key, credential)
