"""Canonical JSON and SHA-256 tests."""

import pytest

from btv_meter import canonical_json, loads_strict, sha256_hex


def test_sorted_keys_and_compact_separators() -> None:
    assert canonical_json({"b": 1, "a": [1, 2]}) == b'{"a":[1,2],"b":1}'


def test_nested_keys_are_sorted() -> None:
    assert canonical_json({"z": {"b": 1, "a": 2}}) == b'{"z":{"a":2,"b":1}}'


def test_unicode_is_nfc_and_utf8() -> None:
    assert canonical_json({"k": "e\u0301"}) == '{"k":"\u00e9"}'.encode()
    assert canonical_json({"k": "e\u0301"}) == canonical_json({"k": "\u00e9"})


def test_bool_is_not_int() -> None:
    assert canonical_json({"a": True}) == b'{"a":true}'
    assert canonical_json({"a": 1}) == b'{"a":1}'
    assert sha256_hex(canonical_json({"a": True})) != sha256_hex(canonical_json({"a": 1}))


@pytest.mark.parametrize("value", [1.5, {"a": 1.0}, [0.1], {"a": {"b": [2.0]}}])
def test_float_is_rejected(value) -> None:
    with pytest.raises(ValueError):
        canonical_json(value)


def test_unsupported_types_and_keys_are_rejected() -> None:
    with pytest.raises(TypeError):
        canonical_json({1: "x"})
    with pytest.raises(TypeError):
        canonical_json({"a": {1, 2}})


def test_duplicate_key_after_normalization_is_rejected() -> None:
    with pytest.raises(ValueError):
        canonical_json({"e\u0301": 1, "\u00e9": 2})


def test_sha256_known_vector() -> None:
    assert sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_large_integers_are_exact() -> None:
    value = 10**30 + 7
    assert canonical_json({"n": value}) == f'{{"n":{value}}}'.encode()


@pytest.mark.parametrize("text", ["1.5", "1e3", '{"a": 2.0}', "NaN", "Infinity", "-Infinity"])
def test_loads_strict_rejects_floats_and_constants(text: str) -> None:
    with pytest.raises(ValueError):
        loads_strict(text)


def test_loads_strict_accepts_integers() -> None:
    assert loads_strict('{"a": 12345678901234567890, "b": true}') == {
        "a": 12345678901234567890,
        "b": True,
    }
