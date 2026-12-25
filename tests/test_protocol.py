"""Check the protocol examples against the JSON Schemas."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

PROTOCOL = Path(__file__).parent.parent / "protocol" / "v1"
SCHEMAS = sorted((PROTOCOL / "schemas").glob("*.schema.json"))
VALID = sorted((PROTOCOL / "examples" / "valid").glob("*.json"))
INVALID = sorted((PROTOCOL / "examples" / "invalid").glob("*.json"))
MAX_PAYLOAD_BYTES = 2048


def _validator(example: Path) -> Draft202012Validator:
    """Return the validator for an example named <schema>[.<case>].json."""
    name = example.name.split(".")[0]
    schema = PROTOCOL / "schemas" / f"{name}.schema.json"
    return Draft202012Validator(json.loads(schema.read_text()))


@pytest.mark.parametrize("schema", SCHEMAS, ids=lambda path: path.name)
def test_schema_is_valid_and_has_example(schema: Path) -> None:
    """Every schema is well-formed and covered by a valid example."""
    Draft202012Validator.check_schema(json.loads(schema.read_text()))
    name = schema.name.split(".")[0]
    assert name in {example.name.split(".")[0] for example in VALID}


@pytest.mark.parametrize("example", VALID, ids=lambda path: path.stem)
def test_valid_example(example: Path) -> None:
    """Valid examples match their schema and fit in one message."""
    payload = json.loads(example.read_text())
    _validator(example).validate(payload)
    assert len(json.dumps(payload).encode()) <= MAX_PAYLOAD_BYTES


@pytest.mark.parametrize("example", INVALID, ids=lambda path: path.stem)
def test_invalid_example(example: Path) -> None:
    """Invalid examples break exactly one rule of their schema."""
    errors = list(_validator(example).iter_errors(json.loads(example.read_text())))
    assert len(errors) == 1, errors
