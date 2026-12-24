"""Marks for a wait. A handler takes the mark before it waits and compares it after: a late
answer is dropped. A mark never repeats, within a process or across them."""

import secrets
from typing import Any

import reflex as rx


def fresh_mark() -> int:
    """52 random bits: exact in the browser too, and never 0 nor -1."""
    return secrets.randbits(52) + 1


def mark_field() -> Any:
    """A state field that holds a mark from the start."""
    return rx.field(default_factory=fresh_mark)
