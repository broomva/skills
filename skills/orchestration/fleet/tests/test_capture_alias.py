"""BRO-4377: the fixture capture tool never writes a registered scope's real id."""
import importlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


def _load(monkeypatch, client):
    if client is None:
        monkeypatch.delenv("FLEET_CAPTURE_CLIENT_SCOPE", raising=False)
    else:
        monkeypatch.setenv("FLEET_CAPTURE_CLIENT_SCOPE", client)
    import capture_fixtures as cf
    return importlib.reload(cf)


def test_the_client_scope_is_written_only_as_its_public_alias(monkeypatch):
    cf = _load(monkeypatch, "realclient")
    assert cf.public_scope("realclient") == "acme"
    assert cf.public_scope("broomva") == "broomva"
    assert cf.public_scope("") == ""


def test_any_other_scope_gets_an_opaque_name(monkeypatch):
    cf = _load(monkeypatch, "realclient")
    assert cf.public_scope("someone-else") == "scope-1"
    assert cf.public_scope("someone-else") == "scope-1"       # stable
    assert cf.public_scope("third") == "scope-2"


@pytest.mark.parametrize("client", [None, "not-registered"])
def test_capture_refuses_when_the_client_scope_is_not_named(monkeypatch, client):
    cf = _load(monkeypatch, client)
    with pytest.raises(cf.ScopeMappingError) as err:
        cf.check_scope_mapping(["broomva", "realclient"])
    assert "realclient" not in str(err.value)                 # the refusal leaks nothing either


def test_capture_proceeds_with_the_client_named_or_with_only_broomva(monkeypatch):
    cf = _load(monkeypatch, "realclient")
    assert cf.check_scope_mapping(["broomva", "realclient"]) == ["realclient"]
    cf = _load(monkeypatch, None)
    assert cf.check_scope_mapping(["broomva"]) == []

