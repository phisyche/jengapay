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
