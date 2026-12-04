"""BRO-4397: which reporters count as real estate is local config, not code."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import portfolio_summary as ps  # noqa: E402


def test_no_config_counts_no_reporter_as_real_estate(monkeypatch, tmp_path):
    monkeypatch.setenv("WEALTH_MGMT_CONFIG", str(tmp_path / "absent.json"))
    assert ps._is_real_estate_reporter("Any Developer S.A.S") is False


def test_a_listed_reporter_counts_as_real_estate(monkeypatch, tmp_path):
    cfg = tmp_path / "wm.json"
    cfg.write_text(json.dumps({"realEstateReceivableReporters": ["example developer"]}))
    monkeypatch.setenv("WEALTH_MGMT_CONFIG", str(cfg))
    assert ps._is_real_estate_reporter("EXAMPLE DEVELOPER S.A.S")
    assert not ps._is_real_estate_reporter("Another Company")


@pytest.mark.parametrize("body", ['{"realEstateReceivableReporters": "x"}', '[1]', '{"realEstateReceivableReporters": [1]}'])
def test_a_mistyped_config_is_an_error(monkeypatch, tmp_path, body):
    cfg = tmp_path / "wm.json"
    cfg.write_text(body)
    monkeypatch.setenv("WEALTH_MGMT_CONFIG", str(cfg))
    with pytest.raises(ValueError):
        ps._is_real_estate_reporter("x")
