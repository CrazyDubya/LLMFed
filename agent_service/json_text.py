"""Reading the JSON the database stores.

A game week decodes tens of thousands of short JSON values, most of them ``null`` or ``[]``, and for those
``json.loads`` spends more time around the decoder than in it. ``read`` calls the decoder directly. Anything
that isn't plain compact JSON text goes to ``json.loads``, so results and errors are the same.
"""

import json
from typing import Any

_scan: Any = json.JSONDecoder().scan_once  # type: ignore[attr-defined]


def read(text: Any) -> Any:
    if type(text) is str:
        try:
            value, end = _scan(text, 0)
        except StopIteration:
            return json.loads(text)
        if end == len(text):
            return value
    return json.loads(text)


__all__ = ["read"]
