"""Zero is a real number here: a wrestler can have no morale at all, or be known to nobody.

``x or 50`` turns a 0 into an average 50, so read a stat that may be missing with
:func:`unless_none` instead.
"""

from __future__ import annotations

from typing import Optional, TypeVar

T = TypeVar("T")


def unless_none(value: Optional[T], default: T) -> T:
    """``value``, or ``default`` when there is none. A 0 stays a 0."""
    return default if value is None else value
