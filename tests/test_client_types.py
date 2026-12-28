"""The web app's copy of the server's types is up to date and readable."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("client_types", ROOT / "scripts/client_types.py")
client_types = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client_types)


def test_the_web_apps_copy_is_up_to_date():
    from api_gateway.main import app
    assert client_types.fields(client_types.OUT.read_text()) == client_types.fields(
        client_types.render(app.openapi())), "run: python scripts/client_types.py"


@pytest.mark.parametrize("schema,expected", [
    ({"$ref": "#/components/schemas/Deal"}, "Deal"),
    ({"anyOf": [{"type": "string"}, {"type": "null"}]}, "string | null"),
    ({"type": "array", "items": {"anyOf": [{"type": "integer"}, {"type": "null"}]}}, "(number | null)[]"),
    ({"enum": ["it's", 2]}, "'it\\'s' | 2"),
    ({"type": "object", "additionalProperties": {"type": "number"}}, "Record<string, number>"),
    ({"type": "object"}, "Record<string, unknown>"),
    ({}, "unknown"),
])
def test_ts_type(schema, expected):
    assert client_types.ts_type(schema) == expected


def test_a_field_with_a_default_is_optional():
    text = client_types.render({"components": {"schemas": {"Deal": {
        "properties": {"fee": {"type": "number"}, "note": {"type": "string"}}, "required": ["fee"]}}}})
    assert "export interface Deal {\n  fee: number;\n  note?: string;\n}" in text
    assert client_types.fields(text) == {("Deal", "fee"), ("Deal", "note")}
