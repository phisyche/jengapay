"""Small shared helpers: the service error type, HTTP error mapping, money conversion."""
from decimal import Decimal
from functools import wraps

from fastapi import HTTPException


class Err(Exception):
    def __init__(self, status: int, msg: str):
        self.status, self.msg = status, msg


def guard(fn):
    """Map service errors (Err) to HTTP errors."""
    @wraps(fn)
    def w(*a, **k):
        try:
            return fn(*a, **k)
        except Err as e:
            raise HTTPException(e.status, e.msg)
    return w


def minor(x: float) -> int:
    """KES (or any 2-decimal currency) to minor units without float drift."""
    return int((Decimal(str(x)) * 100).to_integral_value())


_COMMON = {"password12", "password123", "1234567890", "12345678910", "qwertyuiop", "qwerty12345", "iloveyou12", "change-me-now", "changeme123", "0123456789"}


def check_password(v: str | None) -> str | None:
    """Length is enforced by the schema. Here: no blank passwords and nothing from a short list of well-known ones."""
    if v is None:
        return v
    if not v.strip():
        raise ValueError("Password cannot be blank")
    if v.lower() in _COMMON:
        raise ValueError("That password is too common. Choose another")
    return v
