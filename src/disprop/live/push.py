"""Silent pushes through Expo's push service (ADR-0021, ADR-0025).

A push carries no content: it only wakes the app, which checks the updates feed itself and decides
on the device how to deliver what it finds (ADR-0024), so Expo, Apple and Google learn only when
one was sent. On iOS it is a background notification, which Apple treats as low priority and may
hold back: it advises at most two or three an hour, and none reach an app the user has force-quit.
On Android it is a high-priority data message, which wakes the app from Doze.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import batched
from typing import Any

from disprop.api.models import Device
from disprop.http import HttpClient

SEND_URL = "https://exp.host/--/api/v2/push/send"
RECEIPTS_URL = "https://exp.host/--/api/v2/push/getReceipts"
# Expo's limits on one request.
MESSAGES_PER_REQUEST = 100
RECEIPTS_PER_REQUEST = 1000
# Expo's error for a token that no longer reaches an app, which is then forgotten.
NOT_REGISTERED = "DeviceNotRegistered"


@dataclass(frozen=True)
class Ticket:
    """Expo's answer to one message: a ticket to ask for its receipt by, or why it was refused."""

    push_token: str
    ticket_id: str | None
    error: str | None


def silent_message(device: Device, sent_at: datetime) -> dict[str, Any]:
    """A push that wakes the app to check for updates, and says only when it was sent."""
    data = {"kind": "updates", "sentAt": sent_at.isoformat()}
    if device.platform == "ios":
        # Apple requires background notifications to go at its low priority.
        return {
            "to": device.push_token,
            "contentAvailable": True,
            "priority": "normal",
            "data": data,
        }
    return {"to": device.push_token, "priority": "high", "data": data}


def _error(answer: Mapping[str, Any]) -> str:
    details = answer.get("details") or {}
    return str(details.get("error") or answer.get("message") or "unknown error")


class ExpoPush:
    def __init__(self, http: HttpClient, access_token: str | None = None) -> None:
        self._http = http
        # Required once enhanced push security is on in the Expo project.
        self._headers = {"Accept": "application/json"}
        if access_token:
            self._headers["Authorization"] = f"Bearer {access_token}"

    def send(self, devices: Sequence[Device], sent_at: datetime) -> list[Ticket]:
        """Wake every device; one ticket per device, in their order."""
        tickets: list[Ticket] = []
        for chunk in batched(devices, MESSAGES_PER_REQUEST):
            messages = [silent_message(device, sent_at) for device in chunk]
            answers = self._http.post_json(SEND_URL, messages, headers=self._headers).json()["data"]
            if len(answers) != len(chunk):
                raise RuntimeError(f"Expo answered {len(answers)} tickets for {len(chunk)} pushes")
            for device, answer in zip(chunk, answers, strict=True):
                ok = answer.get("status") == "ok"
                tickets.append(
                    Ticket(
                        push_token=device.push_token,
                        ticket_id=answer.get("id") if ok else None,
                        error=None if ok else _error(answer),
                    )
                )
        return tickets

    def receipts(self, ticket_ids: Sequence[str]) -> dict[str, str | None]:
        """Each ticket's receipt that Expo has: None when it reached Apple or Google, else the
        error. Expo keeps receipts for a day."""
        receipts: dict[str, str | None] = {}
        for chunk in batched(ticket_ids, RECEIPTS_PER_REQUEST):
            response = self._http.post_json(
                RECEIPTS_URL, {"ids": list(chunk)}, headers=self._headers
            )
            for ticket_id, answer in response.json()["data"].items():
                receipts[ticket_id] = None if answer.get("status") == "ok" else _error(answer)
        return receipts
