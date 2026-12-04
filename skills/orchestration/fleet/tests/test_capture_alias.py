"""BRO-4377: the fixture capture tool never writes the client scope's real id."""
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def test_the_client_scope_is_written_only_as_its_public_alias(monkeypatch):
    monkeypatch.setenv("FLEET_CAPTURE_CLIENT_SCOPE", "realclient")
    import capture_fixtures as cf
    cf = importlib.reload(cf)
    assert cf.public_scope("realclient") == "acme"
    assert cf.public_scope("broomva") == "broomva"
    assert cf.public_scope("") == ""


def test_no_client_scope_configured_maps_nothing(monkeypatch):
    monkeypatch.delenv("FLEET_CAPTURE_CLIENT_SCOPE", raising=False)
    import capture_fixtures as cf
    cf = importlib.reload(cf)
    assert cf.public_scope("acme") == "acme" and cf.public_scope("other") == "other"
