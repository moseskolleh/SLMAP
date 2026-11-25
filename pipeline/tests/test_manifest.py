"""The manifest is the contract. ROADMAP 0.3, 0.9, 0.10.

Validating it here means a malformed manifest fails the pipeline, where the
error is legible, rather than the web build, where it is not.
"""
import json

import pytest
from jsonschema import Draft202012Validator, FormatChecker


def errors(schema: dict, instance: dict) -> list[str]:
    v = Draft202012Validator(schema, format_checker=FormatChecker())
    return [
        f"{'/'.join(str(p) for p in e.path) or '(root)'}: {e.message}"
        for e in sorted(v.iter_errors(instance), key=lambda e: list(e.path))
    ]


def test_schema_is_itself_valid(schema):
    Draft202012Validator.check_schema(schema)


def test_committed_manifest_matches_the_schema(schema, manifest):
    assert errors(schema, manifest) == []


def test_publish_py_validates_with_the_same_schema(manifest):
    """publish.py must be checking the manifest against data/manifest.schema.json
    and not some second, drifting copy of the rules."""
    import publish

    assert publish.validate(manifest) == []


def test_every_layer_points_at_a_methods_page(manifest, root):
    # docs/methods/README.md: "Every layer needs a page here before it ships.
    # No exceptions, no 'we'll write it later.'"
    for layer in manifest["layers"]:
        doc = root / "docs" / "methods" / f"{layer['methods']}.md"
        assert doc.exists(), f"layer {layer['id']} points at a missing {doc}"


def test_no_layer_claims_ready_without_earning_it(manifest):
    for layer in manifest["layers"]:
        if layer["status"] != "ready":
            continue
        assert layer["url"], f"{layer['id']} is ready with no url"
        assert layer["updated"], f"{layer['id']} is ready with no updated date"
        assert layer["citation"], f"{layer['id']} is ready with no citation"


def test_every_reader_facing_string_has_both_languages(manifest):
    """ROADMAP 9.1: the Krio is machine-drafted and unreviewed, which is a
    launch blocker. Missing entirely is worse still — the panel would silently
    fall back to English and nobody would notice the gap."""
    for layer in manifest["layers"]:
        for field in ("title", "blurb"):
            assert layer[field].get("en"), f"{layer['id']}.{field} has no English"
            assert layer[field].get("kri"), f"{layer['id']}.{field} has no Krio"


@pytest.mark.parametrize(
    "mutate,why",
    [
        (lambda m: m.update(schemaVersion=2), "an unknown schema version"),
        (lambda m: m["layers"][0].update(status="ready"), "ready with no url"),
        (lambda m: m["layers"][0].update(kind="satellite"), "an unknown layer kind"),
        (lambda m: m["layers"][0].update(id="Flood Frequency"), "an id with spaces and capitals"),
        (lambda m: m["admin"].update(status="blocked"), "admin blocked with no explanation"),
        (lambda m: m["admin"]["levels"][2].pop("blocker"), "a level blocked with no explanation"),
        (
            lambda m: m["layers"][0].update(adminLevel="district"),
            "an adminLevel that is not a level id",
        ),
        (lambda m: m["layers"][0]["title"].pop("kri"), "a string with no Krio"),
        (lambda m: m.pop("stats"), "no stats entry"),
        (lambda m: m.update(unexpected="x"), "an unknown top-level field"),
    ],
)
def test_schema_rejects(schema, manifest, mutate, why):
    broken = json.loads(json.dumps(manifest))
    mutate(broken)
    assert errors(schema, broken), f"schema accepted {why}"
