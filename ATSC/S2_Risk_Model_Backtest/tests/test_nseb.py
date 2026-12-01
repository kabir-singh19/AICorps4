"""Method D (NS-EB): graph, smoothing, rolling-origin gate and reproducibility (no database)."""
import numpy as np
import pandas as pd
import pytest
from scipy.sparse import csr_matrix

from S2_Risk_Model_Backtest import nseb
from S2_Risk_Model_Backtest.ranking import rank_sites


def chain_xy():
    # three sites on a line: 0 -- 100 m -- 1 -- 100 m -- 2 ; 0 and 2 are 200 m apart
    return np.array([[0.0, 0.0], [100.0, 0.0], [200.0, 0.0]])


def random_xy(n=300, seed=3):
    return np.random.default_rng(seed).uniform(0, 1500, size=(n, 2))


def test_adjacency_rows_sum_to_one_and_no_self_loops():
    dist, pairs = nseb.distance_matrix(random_xy(), 250)
    assert pairs > 0
    for h in (100, 250, 500):
        w = nseb.adjacency(dist, h)
        sums = np.asarray(w.sum(axis=1)).ravel()
        has = np.asarray((dist != 0).sum(axis=1)).ravel() > 0
        assert np.allclose(sums[has], 1.0)
        assert np.all(sums[~has] == 0)
        assert w.diagonal().sum() == 0
        assert (w.data >= 0).all() and isinstance(w, csr_matrix)


def test_isolated_sites_keep_their_count():
    xy = np.array([[0.0, 0.0], [100.0, 0.0], [5000.0, 5000.0]])
    dist, _ = nseb.distance_matrix(xy, 250)
    w = nseb.adjacency(dist, 250)
    out = nseb.smooth(np.array([2.0, 4.0, 7.0]), w, 0.5)
    assert out[2] == 7.0 and out[0] == pytest.approx(0.5 * 2 + 0.5 * 4)


def test_toy_chain_by_hand():
    dist, pairs = nseb.distance_matrix(chain_xy(), 250)
    assert pairs == 3
    h, alpha = 100.0, 0.6
    w = nseb.adjacency(dist, h)
    e1, e2 = np.exp(-1.0), np.exp(-2.0)
    n = np.array([5.0, 1.0, 0.0])
    # site 0: neighbours 1 (100 m) and 2 (200 m); site 1: neighbours 0 and 2 (both 100 m); site 2: like site 0
    expect = np.array([
        alpha * 5 + (1 - alpha) * (e1 * 1 + e2 * 0) / (e1 + e2),
        alpha * 1 + (1 - alpha) * (e1 * 5 + e1 * 0) / (e1 + e1),
        alpha * 0 + (1 - alpha) * (e1 * 1 + e2 * 5) / (e1 + e2)])
    assert np.allclose(nseb.smooth(n, w, alpha), expect, atol=1e-6)
    assert nseb.smooth(n, w, alpha).sum() != n.sum()  # weights are row- not column-normalized


def test_alpha_one_reproduces_c_ranking_exactly():
    rng = np.random.default_rng(1)
    n_eb = rng.gamma(2.0, 0.05, 300)
    p_kabc, p_ka = rng.uniform(0.2, 0.4, 300), rng.uniform(0.02, 0.08, 300)
    length = rng.uniform(0.04, 0.1, 300)
    dist, _ = nseb.distance_matrix(random_xy(), 250)
    w = nseb.adjacency(dist, 250)
    c_ka = (n_eb * p_kabc) * p_ka  # method C's operation order
    d = nseb.ns_eb(n_eb, p_kabc, p_ka, w, 1.0)
    assert np.array_equal(d["ka"], c_ka)
    ids = np.arange(300)
    assert np.array_equal(rank_sites(ids, d["ka"] / length), rank_sites(ids, c_ka / length))
    # and alpha < 1 does change something
    assert not np.array_equal(nseb.ns_eb(n_eb, p_kabc, p_ka, w, 0.7)["ka"], c_ka)


def test_smoothing_conserves_nothing_but_stays_between_extremes():
    dist, _ = nseb.distance_matrix(random_xy(), 250)
    w = nseb.adjacency(dist, 250)
    n = np.random.default_rng(2).gamma(1.0, 1.0, 300)
    out = nseb.smooth(n, w, 0.5)
    assert out.min() >= n.min() - 1e-12 and out.max() <= n.max() + 1e-12
    with pytest.raises(ValueError):
        nseb.smooth(n, w, 0.0)


def crash_rows(dates):
    return pd.DataFrame({"date": pd.to_datetime(dates), "year": pd.to_datetime(dates).year, "site_id": "1"})


def test_fold_rejects_post_cutoff_row_and_excludes_it_from_fit_rows():
    c = crash_rows(["2018-05-01", "2019-12-31", "2020-01-02"])
    with pytest.raises(ValueError, match="leakage"):
        nseb.fold_gate(c["date"], "2019-12-31")
    rows, excluded = nseb.fold_rows(c, 2019)  # the fold never receives the 2020 row
    assert excluded == 1 and rows["date"].max() <= pd.Timestamp("2019-12-31")
    # a gate-passing frame that someone seeds with a later row is refused
    seeded = pd.concat([rows, crash_rows(["2021-03-03"])], ignore_index=True)
    with pytest.raises(ValueError, match="leakage"):
        nseb.fold_gate(seeded["date"], "2019-12-31")


def test_selection_rule_and_ties():
    r = [{"alpha": 0.5, "h": 100, "mean_capture": 0.5}, {"alpha": 0.9, "h": 500, "mean_capture": 0.5},
         {"alpha": 0.9, "h": 100, "mean_capture": 0.5}, {"alpha": 0.7, "h": 250, "mean_capture": 0.4}]
    assert nseb.select_best(r) == {"alpha": 0.9, "h": 100, "mean_capture": 0.5}


def test_same_config_gives_same_ranking_hash():
    rng = np.random.default_rng(7)
    xy = random_xy()
    n_eb, p1, p2 = rng.gamma(2, 0.05, 300), rng.uniform(.2, .4, 300), rng.uniform(.02, .08, 300)
    length = rng.uniform(.04, .1, 300)
    ids = np.arange(1, 301)

    def run():
        dist, _ = nseb.distance_matrix(xy, 250)
        d = nseb.ns_eb(n_eb, p1, p2, nseb.adjacency(dist, 250), 0.7)
        rate = d["ka"] / length
        rank = rank_sites(ids, rate)
        mask = nseb.flag_by_length(rank, length, share=0.11, tolerance=None)
        return nseb.rank_hash(ids, rate, rank, mask)
    assert run() == run()
    assert len(run()) == 64


def test_capture_and_contiguity():
    assert nseb.capture({"a", "b"}, ["a", None, "c", "b"]) == 0.5
    xy = np.array([[0.0, 0], [160, 0], [320, 0], [2000, 0], [2160, 0], [9000, 0]])
    dist, _ = nseb.distance_matrix(xy, 250)
    lengths = np.full(6, 0.1)
    c = nseb.contiguity(np.array([True, True, True, True, True, True]), dist, lengths)
    assert c["corridors"] == 3 and c["singletons"] == 1 and c["mean_length_mi"] == pytest.approx(0.2)
    assert nseb.contiguity(np.zeros(6, bool), dist, lengths)["corridors"] == 0


def test_graph_edge_values_use_exponential_decay():
    dist, _ = nseb.distance_matrix(np.array([[0.0, 0], [100, 0], [0, 150]]), 250)
    w = nseb.adjacency(dist, 100.0)
    # site 0 neighbours: 1 at 100 m, 2 at 150 m
    a, b = np.exp(-1.0), np.exp(-1.5)
    assert w[0, 1] == pytest.approx(a / (a + b), rel=1e-6)
