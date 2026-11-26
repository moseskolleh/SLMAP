"""pipeline/gcp.py: the one Google identity the flood pipeline runs as.
ROADMAP 3.2.

The service-account key is the most damaging secret this repository has. In
Actions it reaches the jobs that talk to Google as an environment variable,
and these tests hold gcp.py to what it promises about it: built in memory,
never written to a file, never printed, and never quoted in an error. Every
key here is generated for the test and is valid for nothing.

Geo tier: google-auth and google-cloud-storage are real here. Earth Engine is
not reached: ee.Initialize is replaced, and the network is unplugged anyway.
"""
import json
import tempfile
import traceback
from pathlib import Path

import config as C
import ee
import gcp
import google.auth
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth.exceptions import DefaultCredentialsError

EMAIL = "slmap-pipeline@slmap-test.iam.gserviceaccount.com"


@pytest.fixture(scope="module")
def private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture
def key_info(private_key) -> dict:
    return {
        "type": "service_account",
        "project_id": "slmap-test",
        "private_key_id": "0123456789abcdef0123456789abcdef01234567",
        "private_key": private_key,
        "client_email": EMAIL,
        "client_id": "123456789012345678901",
        "token_uri": "https://oauth2.googleapis.com/token",
    }


def secret_lines(private_key: str) -> list[str]:
    """The key's base64 body, line by line: any one of them in output is a leak."""
    return [line for line in private_key.splitlines() if line and "PRIVATE KEY" not in line]


def leaked(text: str, private_key: str) -> list[str]:
    return [line for line in secret_lines(private_key) if line in text]


def tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def sealed(tmp_path, monkeypatch):
    """Every place a key could be written, empty and watched: the working
    directory, HOME (~/.config), the temp directory and GITHUB_ENV."""
    places = {name: tmp_path / name for name in ("cwd", "home", "tmp")}
    for p in places.values():
        p.mkdir()
    monkeypatch.chdir(places["cwd"])
    monkeypatch.setenv("HOME", str(places["home"]))
    monkeypatch.setenv("TMPDIR", str(places["tmp"]))
    monkeypatch.setattr(tempfile, "tempdir", str(places["tmp"]))
    github_env = tmp_path / "github_env"
    monkeypatch.setenv("GITHUB_ENV", str(github_env))
    yield tmp_path
    assert tree(tmp_path) == {}, "something was written to disk"
    assert not github_env.exists()


def test_a_key_in_the_environment_is_used_in_memory_and_only_its_email_printed(
    sealed, monkeypatch, capsys, key_info, private_key
):
    monkeypatch.setenv(gcp.KEY_ENV, json.dumps(key_info))
    creds = gcp.credentials()

    assert creds.service_account_email == EMAIL
    assert set(creds.scopes) == set(gcp.SCOPES)
    assert "https://www.googleapis.com/auth/earthengine" in creds.scopes
    out = capsys.readouterr()
    assert EMAIL in out.out
    assert not leaked(out.out + out.err, private_key)
    assert "PRIVATE KEY" not in out.out + out.err
    assert key_info["private_key_id"] not in out.out + out.err


def _refusal(monkeypatch, value: str) -> str:
    """Everything the CredentialsError for this key text shows: the traceback
    a job log prints, and every attribute of every exception in the chain
    that traceback walks, which is what an error reporter would send."""
    monkeypatch.setenv(gcp.KEY_ENV, value)
    with pytest.raises(gcp.CredentialsError) as caught:
        gcp.credentials()
    parts = ["".join(traceback.format_exception(caught.value))]
    e = caught.value
    while e is not None:
        parts.append(repr(vars(e)))
        e = e.__cause__ or (None if e.__suppress_context__ else e.__context__)
    return "\n".join(parts)


def test_a_key_that_is_not_json_is_refused_without_quoting_it(
    sealed, monkeypatch, capsys, key_info, private_key
):
    """json.loads fails with an error that keeps the whole text it was given,
    as .doc: chained to the refusal, it would carry the key along with it."""
    log = _refusal(monkeypatch, json.dumps(key_info)[:-1] + ",}")
    assert "is not JSON" in log
    assert not leaked(log + "".join(capsys.readouterr()), private_key)


def test_a_key_whose_private_key_is_corrupt_is_refused_without_quoting_it(
    sealed, monkeypatch, capsys, key_info, private_key
):
    body = secret_lines(private_key)
    corrupt = private_key.replace(body[3], body[3][::-1])
    log = _refusal(monkeypatch, json.dumps({**key_info, "private_key": corrupt}))
    assert EMAIL in log and "could not load its private key" in log
    assert not leaked(log + "".join(capsys.readouterr()), corrupt)


@pytest.mark.parametrize(
    ("value", "match"),
    [
        ("", "set but empty"),
        ("   \n", "set but empty"),
        (json.dumps({"type": "authorized_user", "refresh_token": "x"}), "'authorized_user'"),
        (json.dumps(["not", "a", "key"]), "'list'"),
    ],
    ids=["empty", "blank", "user-credentials", "not-an-object"],
)
def test_a_key_variable_that_holds_no_service_account_key_is_refused(
    sealed, monkeypatch, value, match
):
    """Set but unusable is an error, never a reason to fall back to whatever
    else the machine has: a job meant to run as the service account must not
    quietly run as someone else. In Actions, a missing secret arrives as ''."""
    assert match in _refusal(monkeypatch, value)


def test_a_key_missing_fields_names_them(sealed, monkeypatch, key_info):
    del key_info["token_uri"]
    assert "['token_uri']" in _refusal(monkeypatch, json.dumps(key_info))


@pytest.fixture
def no_key(monkeypatch):
    monkeypatch.delenv(gcp.KEY_ENV, raising=False)


def test_without_a_key_application_default_credentials_are_asked_for_the_scopes(
    sealed, no_key, monkeypatch, capsys
):
    """Never a bare google.auth.default(): a service account asked that way
    gets a token with no scopes, which Earth Engine refuses."""
    asked = []
    found = object()
    monkeypatch.setattr(google.auth, "default",
                        lambda **kw: asked.append(kw) or (found, "slmap-test"))
    assert gcp.credentials() is found
    assert asked == [{"scopes": list(gcp.SCOPES)}]
    assert "application default" in capsys.readouterr().out


def test_without_adc_earth_engines_stored_credentials_are_used(sealed, no_key, monkeypatch):
    """What `earthengine authenticate` writes when gcloud is not installed,
    and what README.md tells a developer to run."""

    def no_adc(**_kw):
        raise DefaultCredentialsError("no ADC here")

    stored = object()
    monkeypatch.setattr(google.auth, "default", no_adc)
    monkeypatch.setattr(ee.data, "get_persistent_credentials", lambda: stored)
    assert gcp.credentials() is stored


def test_with_no_credentials_at_all_the_error_says_where_to_put_them(
    sealed, no_key, monkeypatch
):
    def no_adc(**_kw):
        raise DefaultCredentialsError("no ADC here")

    def nothing_stored():
        raise ee.EEException("Please authorize access to your Earth Engine account")

    monkeypatch.setattr(google.auth, "default", no_adc)
    monkeypatch.setattr(ee.data, "get_persistent_credentials", nothing_stored)
    with pytest.raises(gcp.CredentialsError, match=gcp.KEY_ENV) as caught:
        gcp.credentials()
    assert "earthengine authenticate" in str(caught.value)


# --- Earth Engine and the bucket, as those credentials ------------------------


@pytest.fixture
def creds(sealed, monkeypatch, key_info):
    monkeypatch.setenv(gcp.KEY_ENV, json.dumps(key_info))
    return gcp.credentials()


def test_earth_engine_is_initialised_with_the_credentials_and_project(creds, monkeypatch):
    calls = []
    monkeypatch.setattr(ee, "Initialize", lambda **kw: calls.append(kw))
    monkeypatch.setattr(C, "GEE_PROJECT", "slmap-test")
    gcp.init_ee(creds)
    assert calls == [{"credentials": creds, "project": "slmap-test"}]


def test_earth_engine_is_not_initialised_without_a_project(creds, monkeypatch):
    calls = []
    monkeypatch.setattr(ee, "Initialize", lambda **kw: calls.append(kw))
    monkeypatch.setattr(C, "GEE_PROJECT", "")
    with pytest.raises(gcp.CredentialsError, match="GEE_PROJECT"):
        gcp.init_ee(creds)
    assert calls == []


def test_the_staging_bucket_is_built_offline_as_the_service_account(creds, monkeypatch):
    """No request is made to build the handle; the network guard would
    refuse one. The client keeps the credentials' own scopes."""
    monkeypatch.setattr(C, "GEE_PROJECT", "slmap-test")
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "slmap-staging")
    bucket = gcp.staging_bucket(creds)
    assert bucket.name == "slmap-staging"
    assert bucket.client.project == "slmap-test"
    assert bucket.client._credentials.service_account_email == EMAIL
    assert set(bucket.client._credentials.scopes) == set(gcp.SCOPES)


@pytest.mark.parametrize(("name", "match"), [("GCS_STAGING_BUCKET", "GCS_STAGING_BUCKET"),
                                              ("GEE_PROJECT", "GEE_PROJECT")])
def test_the_staging_bucket_needs_its_name_and_project(creds, monkeypatch, name, match):
    monkeypatch.setattr(C, "GEE_PROJECT", "slmap-test")
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "slmap-staging")
    monkeypatch.setattr(C, name, "")
    with pytest.raises(gcp.CredentialsError, match=match):
        gcp.staging_bucket(creds)
