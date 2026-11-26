"""Google credentials for Earth Engine and the staging bucket. ROADMAP 3.2.

One identity does both jobs: it starts Earth Engine exports, and Earth Engine
writes them to GCS_STAGING_BUCKET as that identity, so the same credentials
then list, download and delete them. Where they come from, in order:

  GEE_SERVICE_ACCOUNT_KEY   the JSON of a service-account key, in the
                            environment. The scheduled workflow sets it from
                            the data-pipeline environment secret, for the
                            jobs that talk to Google and no others.
  Application Default       `gcloud auth application-default login`, or
  Credentials               `earthengine authenticate` where gcloud is
                            installed; Workload Identity Federation later,
                            with no change here.
  Earth Engine's own        `earthengine authenticate` without gcloud, which
  stored credentials        writes a refresh token under ~/.config/earthengine.

The key is parsed in memory and never written anywhere: not to a file, not to
GITHUB_ENV. A key file on a runner can be read by every later step of the job,
and by anything those steps install. Only the account's email is ever printed.

The scopes are stated, never left to a library default. Earth Engine
initialised with nothing but GOOGLE_APPLICATION_CREDENTIALS asks
google.auth.default() for credentials without scopes, and a service account
asked that way gets a token that can do nothing.

Every Google library is imported inside the function that needs it: the
light test tier, which has none of them, starts an export through this module
against a stand-in Earth Engine.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402

#: Earth Engine, and Cloud Storage for the staging bucket. cloud-platform
#: covers the bucket; the earthengine scope is the one Earth Engine documents.
SCOPES = (
    "https://www.googleapis.com/auth/earthengine",
    "https://www.googleapis.com/auth/cloud-platform",
)

KEY_ENV = "GEE_SERVICE_ACCOUNT_KEY"

#: What a service-account key must hold for google-auth to sign with it.
_KEY_FIELDS = ("client_email", "private_key", "token_uri")


class CredentialsError(RuntimeError):
    """No usable credentials. The message says where they were looked for and
    never contains any part of a key."""


def _from_key(raw: str):
    """Service-account credentials from the key's JSON text, in memory."""
    if not raw.strip():
        raise CredentialsError(
            f"{KEY_ENV} is set but empty. In GitHub Actions that is a missing "
            f"secret: add the service-account key to the data-pipeline environment."
        )
    try:
        info = json.loads(raw)
    except json.JSONDecodeError as e:
        # Not chained: a JSONDecodeError keeps the whole text it failed on, as
        # .doc, and whatever reports this error would carry the key with it.
        raise CredentialsError(
            f"{KEY_ENV} is not JSON (line {e.lineno}, column {e.colno}). It must be "
            f"the whole key file Google Cloud downloads, pasted as the secret's value."
        ) from None
    if not isinstance(info, dict) or info.get("type") != "service_account":
        found = info.get("type") if isinstance(info, dict) else type(info).__name__
        raise CredentialsError(
            f"{KEY_ENV} is not a service-account key (its type is {found!r}). "
            f"Create a key for the pipeline's service account and use that."
        )
    missing = [f for f in _KEY_FIELDS if not info.get(f)]
    if missing:
        raise CredentialsError(f"{KEY_ENV} is a service-account key without {missing}")

    from google.oauth2 import service_account

    try:
        creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    except ValueError as e:
        # Named but not quoted, and not chained: an error raised while parsing
        # the private key is not something to risk printing into a job log.
        raise CredentialsError(
            f"{KEY_ENV} names {info['client_email']}, but google-auth could not load "
            f"its private key ({type(e).__name__}). Create a new key."
        ) from None
    print(f"credentials: service account {creds.service_account_email} ({KEY_ENV})")
    return creds


def _ambient():
    """Credentials this machine already has: Application Default Credentials,
    then Earth Engine's stored refresh token."""
    import google.auth
    from google.auth.exceptions import DefaultCredentialsError

    try:
        creds, _project = google.auth.default(scopes=list(SCOPES))
    except DefaultCredentialsError:
        pass
    else:
        who = getattr(creds, "service_account_email", None) or "a user account"
        print(f"credentials: application default, {who}")
        return creds

    # The refresh token `earthengine authenticate` writes when gcloud is not
    # installed. ADC never reads it, but README.md and .env.example tell a
    # developer to run exactly that command. It carries the scopes it was
    # granted with, Earth Engine's and Cloud Storage's among them.
    import ee

    try:
        creds = ee.data.get_persistent_credentials()
    except ee.EEException:
        raise CredentialsError(
            f"no Google credentials. In GitHub Actions, {KEY_ENV} must hold the "
            f"service-account key (the data-pipeline environment secret). Locally, "
            f"run `earthengine authenticate`."
        ) from None
    print("credentials: Earth Engine's stored credentials (earthengine authenticate)")
    return creds


def credentials():
    """The one set of Google credentials for this run, scoped for Earth
    Engine and Cloud Storage. ROADMAP 3.2.

    A key in GEE_SERVICE_ACCOUNT_KEY wins, and a key that is set but unusable
    is an error rather than a reason to try something else: a job that meant
    to run as the service account must not quietly run as anyone else.
    """
    raw = os.environ.get(KEY_ENV)
    return _ambient() if raw is None else _from_key(raw)


def _require_project() -> None:
    # Checked here rather than left to the client libraries: given no project,
    # both go looking for one, on the network, and fail somewhere else.
    if not C.GEE_PROJECT:
        raise CredentialsError(
            "GEE_PROJECT is unset: Earth Engine needs the Google Cloud project "
            "registered for it. See pipeline/.env.example."
        )


def init_ee(creds) -> None:
    """Initialise Earth Engine as `creds`, billed to GEE_PROJECT."""
    _require_project()
    import ee

    ee.Initialize(credentials=creds, project=C.GEE_PROJECT)


def staging_bucket(creds):
    """The GCS_STAGING_BUCKET handle Earth Engine's exports land in. Building
    it makes no request; the first listing or download does."""
    _require_project()
    if not C.GCS_STAGING_BUCKET:
        raise CredentialsError(
            "GCS_STAGING_BUCKET is unset. Earth Engine exports to Google Cloud "
            "Storage, never to R2; see pipeline/.env.example."
        )
    from google.cloud import storage

    return storage.Client(project=C.GEE_PROJECT, credentials=creds).bucket(C.GCS_STAGING_BUCKET)
