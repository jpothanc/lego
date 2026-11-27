"""Canonical error taxonomy. Every API error leaves as
{"error": {"code", "message", "details"}} with a stable HTTP status."""
from __future__ import annotations

from typing import Any


class LegoError(Exception):
    code = "error"
    status = 400

    def __init__(self, message: str, details: Any = None):
        super().__init__(message)
        self.message = message
        self.details = details

    def to_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details is not None:
            body["details"] = self.details
        return {"error": body}


class ValidationFailed(LegoError):
    """details: list of {"field", "message"}."""
    code = "validation_failed"
    status = 422


class NotFound(LegoError):
    code = "not_found"
    status = 404


class Forbidden(LegoError):
    code = "forbidden"
    status = 403


class Unauthenticated(LegoError):
    code = "unauthenticated"
    status = 401


class Conflict(LegoError):
    """Optimistic-concurrency failure or uniqueness clash."""
    code = "conflict"
    status = 409


class InvalidTransition(LegoError):
    code = "invalid_transition"
    status = 422


def field_error(field: str, message: str) -> dict[str, str]:
    return {"field": field, "message": message}
