"""The database's JSON reader gives what json.loads gives, errors included."""

import json

import pytest

from agent_service import json_text


@pytest.mark.parametrize("text", [
    "null", "[]", "{}", "true", "0", "-1.5e3", '"caf\\u00e9 \\ud83d\\ude00"', '{"a": [1, {"b": null}]}',
    " [1]", "[1] ", "\n{}\n", "NaN", "[Infinity]", b'{"a": 1}', bytearray(b"[2]"),
])
def test_same_value(text):
    assert repr(json_text.read(text)) == repr(json.loads(text))


@pytest.mark.parametrize("text", ["", " ", "[1", "{'a': 1}", "[1] x", "nul", '"open', "\ufeff[]", b""])
def test_same_error(text):
    with pytest.raises(json.JSONDecodeError) as plain:
        json.loads(text)
    with pytest.raises(json.JSONDecodeError) as ours:
        json_text.read(text)
    assert str(ours.value) == str(plain.value)
