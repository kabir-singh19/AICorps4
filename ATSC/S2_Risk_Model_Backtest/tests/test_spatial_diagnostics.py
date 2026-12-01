"""Post-hoc spatial diagnostics: known-answer tests on small synthetic inputs."""
import numpy as np
import pytest

from S2_Risk_Model_Backtest import nseb
from S2_Risk_Model_Backtest import spatial_diagnostics as sd


def line_graph(n=60, step=160.0, h=250.0):
    xy = np.column_stack([np.arange(n) * step, np.zeros(n)])
    dist, _ = nseb.distance_matrix(xy, 250)
    return xy, nseb.adjacency(dist, h)


def test_morans_i_detects_clustering_and_not_noise():
    _, w = line_graph()
    clustered = np.repeat([5.0, 0.0, 4.0, 0.0, 6.0, 0.0], 10)
    r = sd.morans_i(clustered, w, 199, 1)
    assert r["I"] > 0.6 and r["p_two_sided"] < 0.05
    noise = np.random.default_rng(0).normal(size=60)
    assert abs(sd.morans_i(noise, w, 199, 1)["I"]) < 0.3
    assert sd.morans_i(noise, w, 199, 1) == sd.morans_i(noise, w, 199, 1)  # seeded
    with pytest.raises(ValueError):
        sd.morans_i(np.ones(60), w)


def test_holm_known_values():
    assert np.allclose(sd.holm([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])
    assert np.allclose(sd.holm([0.5, 0.5]), [1.0, 1.0])
    assert sd.holm([0.4, 0.9]).max() <= 1.0


def test_jaccard_and_kendall():
    assert sd.jaccard([1, 1, 0, 0], [0, 1, 1, 0]) == pytest.approx(1 / 3)
    assert sd.jaccard([0, 0], [0, 0]) == 1.0
    assert sd.kendall([1, 2, 3, 4], [1, 2, 3, 4]) == pytest.approx(1.0)
    assert sd.kendall([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)


def test_event_hits_blocks_and_bootstrap_shapes():
    ev = ["a", "b", None, "c", "a"]
    hits = sd.event_hits(ev, {"a", "c"})
    assert hits.tolist() == [True, False, False, True, True]
    cell = {"a": 1, "b": 1, "c": 2}
    blocks = sd.block_ids(ev, cell)
    assert blocks[0] == blocks[1] == blocks[4] == 1 and blocks[2] < 0 and blocks[3] == 2
    hit = np.column_stack([hits, ~hits])
    draws, nb = sd.block_bootstrap(hit, blocks, 200, 3)
    assert nb == 3 and draws.shape == (200, 2)
    assert np.allclose(draws.sum(axis=1), 1.0)  # captured + missed share of the same resampled events
    again, _ = sd.block_bootstrap(hit, blocks, 200, 3)
    assert np.array_equal(draws, again)
    iid = sd.iid_draws(hit, 200, 3)
    assert np.allclose(iid.sum(axis=1), 1.0)


def test_block_bootstrap_wider_than_iid_when_clustered():
    rng = np.random.default_rng(5)
    blocks = np.repeat(np.arange(20), 10)
    p = np.repeat(rng.uniform(0.1, 0.9, 20), 10)  # capture varies by block
    hit = (rng.uniform(size=200) < p)[:, None]
    b, _ = sd.block_bootstrap(hit, blocks, 1000, 1)
    i = sd.iid_draws(hit, 1000, 1)
    assert b.std() > i.std()


def test_p_two_sided_and_ci():
    assert sd.p_two_sided(np.full(999, 0.1)) < 0.01
    assert sd.p_two_sided(np.linspace(-1, 1, 1000)) > 0.9
    lo, hi = sd.ci(np.arange(101))
    assert lo == pytest.approx(2.5) and hi == pytest.approx(97.5)


def test_curve_positions_and_auc():
    lengths = np.full(100, 0.07)
    rank = np.arange(1, 101)  # site i has rank i+1
    inside = sd.curve_positions(rank, lengths)
    assert inside.shape == (100, len(sd.AUC_GRID))
    assert inside[0].all() and not inside[99, :-1].any()
    # a perfect ranker (events on the top sites) beats a bad one
    good = np.repeat(inside[:5][None, :, :], 3, axis=0).reshape(15, -1)
    bad = inside[-15:]
    out = sd.curve_auc({"B": bad, "C": good, "D": good}, 200, 1)
    assert out["methods"]["C"]["auc"] > out["methods"]["B"]["auc"]
    assert out["differences"]["D-C"]["difference"] == 0.0
    assert out["differences"]["C-B"]["ci_low"] > 0


def test_diagnostics_section_renders():
    ci2 = {"difference": 0.01, "ci_low": -0.02, "ci_high": 0.04}
    auc = {"methods": {m: {"auc": 0.7, "ci_low": 0.6, "ci_high": 0.8} for m in "BCD"},
           "differences": {k: ci2 for k in ("D-C", "D-B", "C-B")}}
    m = {"I": 0.05, "z": 1.2, "p_two_sided": 0.2}
    d = {"morans_i": {"ka": m, "kabc": m}, "morans_i_D": {"ka": m, "kabc": m},
         "block_bootstrap": {"unit": "u", "resamples": 1000, "comparisons": 1, "rows": [
             {"target": "KA", "scenario": "11pct", "pair": "D-C", "difference": 0.0, "iid_width": 0.1, "block_width": 0.2,
              "blocks": 50, "holm_p_iid": 1.0, "holm_p_block": 1.0}]},
         "capture_curve_auc": {"KA": auc, "KABC": auc},
         "agreement_11pct_ka": {"jaccard": {"A-C": 0.5}, "kendall_tau_C_D_ranks": 0.9, "kendall_tau_B_C_ranks": 0.8}}
    text = "\n".join(sd.diagnostics_section(d))
    assert "not used for selection" in text and "Moran" in text and "100%" in text
