"""Whose records a request reads and writes.

The app sends the name picked on the sign-in screen as X-User-Id. That keeps demo students
apart. It is not a login: anyone can pick any name. Requests without it share the "" student.
"""
from __future__ import annotations

from contextvars import ContextVar
from urllib.parse import unquote

from fastapi import Header

_student: ContextVar[str] = ContextVar("student", default="")


def normal(name: str) -> str:
    """One spelling per name. ı and i count as one letter, so "IŞIL", "Işıl" and "ışıl" are the same student."""
    return " ".join(name.split()).casefold().replace("i\u0307", "i").replace("ı", "i")


async def use_student(x_user_id: str | None = Header(None)) -> None:
    """Router dependency. Async on purpose: a value set in a worker thread would not reach the endpoint."""
    # Browsers only allow Latin-1 in headers, so the app percent-encodes names such as "Çığ".
    _student.set(normal(unquote(x_user_id or "")))


def student() -> str:
    return _student.get()
