"""End-to-end Method D run on the real S1 database (skipped without DATABASE_URL).

Uses a reduced grid and one fold so it finishes in about a minute; the full run is
`python -m S2_Risk_Model_Backtest.nseb --config config/citywide_v1_2_nseb.json`.
"""
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytestmark = pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="DATABASE_URL not set")

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "S2_Risk_Model_Backtest" / "config" / "citywide_v1_2_nseb.json"
REFERENCE = ROOT / "integration" / "artifacts" / "s2-citywide-v1.1-2026-11-08"


@pytest.mark.skipif(not REFERENCE.exists(), reason="v1.1 reference run not present")
def test_nseb_run_end_to_end(tmp_path):
    from S2_Risk_Model_Backtest import nseb
    cfg = json.loads(CONFIG.read_text())
    cfg["nseb"] = {"alphas": [0.7, 1.0], "hs": [250],
                   "folds": [{"cutoff": 2021, "first_label_year": 2019}]}
    path = tmp_path / "cfg.json"
    path.write_text(json.dumps(cfg))
    rc = nseb.main(["--config", str(path), "--run-id", "t-nseb", "--out-root", str(tmp_path),
                    "--reference-run", str(REFERENCE)])
    assert rc == 0
    out = tmp_path / "t-nseb"
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["independent_refit_reproduced"] is True and manifest["latest_pointer_changed"] is False
    assert not (tmp_path / "LATEST").exists()
    card = (out / "model_card.md").read_text()
    for text in ("## Method D (NS-EB)", "Equal-length comparison", "Contiguity diagnostic", nseb.D_LABEL):
        assert text in card
    ro = json.loads((out / "nseb_rolling_origin.json").read_text())
    assert ro["selected_before_test_window_evaluation"] and len(ro["folds"]) == 1
    # alpha = 1 row of the grid is exactly C's fold capture
    one = next(g for g in ro["grid"] if g["alpha"] == 1.0)
    assert one["fold_capture"][0] == pytest.approx(ro["method_c"]["fold_capture"][0])
    bt = json.loads((out / "nseb_backtest.json").read_text())
    assert {"D-A", "D-C", "D-B"} <= set(bt["targets"]["KA"][0]["differences"])
    assert (out / "capture_vs_share_nseb.png").stat().st_size > 0


def test_nseb_refuses_existing_run_folder(tmp_path):
    from S2_Risk_Model_Backtest import nseb
    (tmp_path / "exists").mkdir()
    assert nseb.main(["--config", str(CONFIG), "--run-id", "exists", "--out-root", str(tmp_path)]) == 1
