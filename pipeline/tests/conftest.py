"""Shared fixtures. `pythonpath = ["pipeline"]` in pyproject.toml is what lets
these tests `import config` the same way the scripts do."""
import json
import socket
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
DOCS = ROOT / "docs" / "methods"

#: Address families that leave the machine. A Unix socket does not.
_NETWORK_FAMILIES = {socket.AF_INET, socket.AF_INET6}


@pytest.fixture(scope="session", autouse=True)
def no_network():
    """Every test runs with the network unplugged. ROADMAP 0.9, 3.2.

    The flood pipeline talks to Earth Engine, Cloud Storage and R2. A test
    that reached one of them by accident would pass on a laptop with
    credentials, fail on CI without them, and in the worst case write to the
    real bucket. The fakes in fakes.py are the only services a test may use.

    Name lookups are refused too: a DNS query is network traffic, and it is
    the first thing any client does. Session-scoped, so session fixtures are
    covered as well as tests.
    """

    def refuse(*_args, **_kwargs):
        raise RuntimeError("tests must not reach the network")

    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def connect(self, address):
        if self.family in _NETWORK_FAMILIES:
            refuse()
        return real_connect(self, address)

    def connect_ex(self, address):
        if self.family in _NETWORK_FAMILIES:
            refuse()
        return real_connect_ex(self, address)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket.socket, "connect", connect)
        mp.setattr(socket.socket, "connect_ex", connect_ex)
        for lookup in ("getaddrinfo", "gethostbyname", "gethostbyname_ex"):
            mp.setattr(socket, lookup, refuse)
        yield


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def manifest() -> dict:
    return json.loads((DATA / "manifest.json").read_text())


@pytest.fixture(scope="session")
def schema() -> dict:
    return json.loads((DATA / "manifest.schema.json").read_text())
