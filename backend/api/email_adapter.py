"""Submit identity links to an operator-configured managed email gateway.

The HTTPS gateway accepts bearer-authenticated POSTs with from, to,
template and link fields. It must preserve the link without click
tracking and use an approved, provider-verified sender. A 2xx means
accepted for delivery, not delivered; explicit rejections must mean
the provider did not accept the message. The endpoint, sender, key,
timeout and link policy are supplied through EXPENSE_IDENTITY__EMAIL.
"""

import asyncio
import logging
from enum import StrEnum
from typing import Annotated, Literal

import httpx
from fastapi import Depends, HTTPException, Request

from .config import IdentityEmailSettings

LinkPurpose = Literal["invitation", "password_reset"]

_logger = logging.getLogger("uvicorn.error.expense.email")
_rejections = frozenset({400, 401, 403, 404, 405, 413, 415, 422, 429})


class DeliveryOutcome(StrEnum):
    """Describe provider submission, not delivery to an inbox."""

    ACCEPTED = "accepted"
    FAILED = "failed"
    AMBIGUOUS = "ambiguous"


class ManagedEmailAdapter:
    """Send one transmission, without redirects or automatic retries."""

    def __init__(
        self,
        settings: IdentityEmailSettings,
        origin: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.origin = origin
        self._transport = transport

    async def send(
        self, purpose: LinkPurpose, recipient: str, credential: str
    ) -> DeliveryOutcome:
        """Submit a fragment link and record only a safe outcome label."""
        outcome = DeliveryOutcome.AMBIGUOUS
        timeout = self.settings.timeout_seconds
        path = "/accept-invitation" if purpose == "invitation" else "/reset"
        try:
            async with asyncio.timeout(timeout):
                async with httpx.AsyncClient(
                    timeout=timeout,
                    follow_redirects=False,
                    trust_env=False,
                    transport=self._transport,
                ) as client, client.stream(
                    "POST",
                    str(self.settings.endpoint),
                    headers={
                        "Authorization": "Bearer "
                        + self.settings.api_key.get_secret_value(),
                    },
                    json={
                        "from": self.settings.verified_sender,
                        "to": recipient,
                        "template": purpose,
                        "link": (
                            f"{self.origin}{path}#credential={credential}"
                        ),
                    },
                ) as result:
                    if result.is_success:
                        outcome = DeliveryOutcome.ACCEPTED
                    elif result.status_code in _rejections:
                        outcome = DeliveryOutcome.FAILED
        except (
            httpx.ConnectError, httpx.ConnectTimeout, httpx.LocalProtocolError
        ):
            outcome = DeliveryOutcome.FAILED
        except (TimeoutError, httpx.RequestError):
            outcome = DeliveryOutcome.AMBIGUOUS
        _logger.info("identity_email_outcome=%s", outcome.value)
        return outcome


def get_email_adapter(request: Request) -> ManagedEmailAdapter:
    """Resolve email delivery only when explicitly configured."""
    identity = request.app.state.identity
    if identity is None or identity.email is None:
        raise HTTPException(status_code=503)
    return ManagedEmailAdapter(identity.email, identity.browser_origin)


EmailAdapterDependency = Annotated[
    ManagedEmailAdapter, Depends(get_email_adapter)
]
