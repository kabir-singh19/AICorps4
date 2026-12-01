"""Post-hoc spatial diagnostics for Method D. None of these is used to select alpha or h.

    morans_i            Moran's I of method C's residuals on the smoothing graph, permutation test
    block_bootstrap     capture CIs when 1 km grid cells (not single crashes) are resampled
    curve_auc           mean capture over 1-30% of length (budget-free summary), paired bootstrap
    holm                Holm-Bonferroni step-down adjustment
    jaccard, kendall    agreement between flagged sets / full rankings

Everything is deterministic given the seed. Inputs are arrays already produced by the run.
"""
from __future__ import annotations

import numpy as np

AUC_GRID = np.linspace(0.01, 0.30, 59)


def morans_i(values, w, n_perm=999, seed=42):
    """Moran's I with a row-normalized sparse W (isolated rows are zero) and a permutation p-value.

    I = (n / S0) * (z' W z) / (z' z), z = values - mean. Two-sided p from n_perm random permutations
    of the values over the sites: (1 + #{|I_perm| >= |I|}) / (1 + n_perm).
    """
    z = np.asarray(values, float)
    z = z - z.mean()
    denom = float(z @ z)
    if denom == 0:
        raise ValueError("residuals have zero variance")
    s0 = float(w.sum())
    n = len(z)

    def stat(v):
        return (n / s0) * float(v @ (w @ v)) / denom
    obs = stat(z)
    rng = np.random.default_rng(seed)
    perm = np.array([stat(rng.permutation(z)) for _ in range(n_perm)])
    p = (1 + int((np.abs(perm) >= abs(obs)).sum())) / (1 + n_perm)
    return {"I": obs, "expected_I": -1.0 / (n - 1), "perm_mean": float(perm.mean()), "perm_sd": float(perm.std(ddof=1)),
            "z": float((obs - perm.mean()) / perm.std(ddof=1)), "p_two_sided": p, "n_perm": n_perm, "n_sites": n}


def holm(pvalues):
    """Holm step-down adjusted p-values, in the input order."""
    p = np.asarray(pvalues, float)
    order = np.argsort(p)
    m = len(p)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (m - rank) * p[i])
        adj[i] = min(1.0, running)
    return adj


def jaccard(a, b):
    a, b = np.asarray(a, bool), np.asarray(b, bool)
    union = int((a | b).sum())
    return float((a & b).sum() / union) if union else 1.0


def kendall(rank_a, rank_b):
    from scipy.stats import kendalltau
    t = kendalltau(rank_a, rank_b)
    return float(t.statistic)


def event_hits(events, flagged):
    """Boolean array: event fell on a flagged site (None = unmatched never counts)."""
    f = set(flagged)
    return np.array([s is not None and s in f for s in events], bool)


def grid_cells(x, y, size_m=1000.0):
    return (np.floor(np.asarray(x) / size_m).astype(np.int64) * 100003 + np.floor(np.asarray(y) / size_m).astype(np.int64))


def block_ids(events, site_cell):
    """Block of each event: its 1 km cell; every unmatched event is its own singleton block."""
    out, nxt = [], -1
    for s in events:
        if s is None:
            out.append(nxt)
            nxt -= 1
        else:
            out.append(int(site_cell[s]))
    return np.array(out)


def block_bootstrap(hit, blocks, resamples=1000, seed=42):
    """Resample blocks with replacement; return the (resamples x methods) capture draws.

    hit: events x methods boolean. A draw picks nblocks blocks and sums hits / events over them.
    """
    uniq, inv = np.unique(blocks, return_inverse=True)
    nb = len(uniq)
    hits = np.zeros((nb, hit.shape[1]))
    cnt = np.zeros(nb)
    np.add.at(hits, inv, hit.astype(float))
    np.add.at(cnt, inv, 1.0)
    rng = np.random.default_rng(seed)
    draws = np.empty((resamples, hit.shape[1]))
    for r in range(resamples):
        pick = rng.integers(0, nb, nb)
        draws[r] = hits[pick].sum(axis=0) / cnt[pick].sum()
    return draws, nb


def iid_draws(hit, resamples=1000, seed=42):
    n = hit.shape[0]
    rng = np.random.default_rng(seed)
    draws = np.empty((resamples, hit.shape[1]))
    for r in range(resamples):
        draws[r] = hit[rng.integers(0, n, n)].sum(axis=0) / n
    return draws


def ci(values):
    lo, hi = np.percentile(values, [2.5, 97.5])
    return float(lo), float(hi)


def p_two_sided(diff_draws):
    """Bootstrap two-sided p for 'difference = 0': 2 * min(P(d <= 0), P(d >= 0)), floored at 1/(R+1)."""
    d = np.asarray(diff_draws)
    r = len(d)
    p = 2 * min((1 + (d <= 0).sum()) / (r + 1), (1 + (d >= 0).sum()) / (r + 1))
    return float(min(p, 1.0))


def curve_positions(rank, lengths, shares=AUC_GRID):
    """For each site, whether it is inside the top-length prefix at each share: sites x shares boolean."""
    order = np.argsort(rank)
    cum = np.cumsum(lengths[order]) / lengths.sum()
    n_at = np.searchsorted(cum, shares, side="right")
    pos = np.empty(len(rank), int)
    pos[order] = np.arange(len(rank))
    return pos[:, None] < n_at[None, :]


def curve_auc(curve_hits, resamples=1000, seed=42):
    """Mean capture over the share grid per method with paired bootstrap CIs.

    curve_hits: {method: events x shares boolean}. Returns auc, CI and paired differences.
    """
    names = sorted(curve_hits)
    stack = np.stack([curve_hits[m] for m in names], axis=1)  # events x methods x shares
    n = stack.shape[0]
    point = stack.mean(axis=0).mean(axis=1)
    rng = np.random.default_rng(seed)
    draws = np.empty((resamples, len(names)))
    for r in range(resamples):
        draws[r] = stack[rng.integers(0, n, n)].mean(axis=0).mean(axis=1)
    col = {m: i for i, m in enumerate(names)}
    out = {"grid": [float(AUC_GRID[0]), float(AUC_GRID[-1])], "methods": {}, "differences": {}}
    for m in names:
        lo, hi = ci(draws[:, col[m]])
        out["methods"][m] = {"auc": float(point[col[m]]), "ci_low": lo, "ci_high": hi}
    for a, b in (("D", "C"), ("D", "B"), ("C", "B")):
        if a in col and b in col:
            d = draws[:, col[a]] - draws[:, col[b]]
            lo, hi = ci(d)
            out["differences"][f"{a}-{b}"] = {"difference": float(point[col[a]] - point[col[b]]), "ci_low": lo, "ci_high": hi}
    return out


def run_diagnostics(sites, xy, w250, rank_by_method, masks, test_crashes, preds, resid_models, cfg):
    """All diagnostics for the final run. masks: {(target, scenario, basis): {method: bool mask}} (A in `hin`)."""
    ids = sites["site_id"].astype(str).to_numpy()
    lengths = sites["risk_length_mi"].to_numpy(float)
    hin = sites["in_hin"].astype(bool).to_numpy()
    R, seed = cfg["bootstrap_resamples"], cfg["seed"]
    cell = dict(zip(ids, grid_cells(xy[:, 0], xy[:, 1])))
    res = {"label": "post-hoc diagnostics, not used for selection", "seed": seed}

    # 1. Moran's I of C's residuals (2023-2025 observed minus 3 x annual prediction), W at h = 250 m
    index = {s: i for i, s in enumerate(ids)}
    obs = {"ka": np.zeros(len(ids)), "kabc": np.zeros(len(ids))}
    for c in test_crashes:
        if c["in_analysis_area"] and c.get("site_id") is not None:
            i = index[str(c["site_id"])]
            if c["severity"] in ("K", "A"):
                obs["ka"][i] += 1
            if c["severity"] in ("K", "A", "B", "C"):
                obs["kabc"][i] += 1
    res["morans_i"] = {}
    for key in ("ka", "kabc"):
        r = obs[key] - 3 * resid_models["C"][key]
        res["morans_i"][key] = morans_i(r, w250, 999, seed)
    # same statistic for D's residuals: does smoothing remove the autocorrelation?
    res["morans_i_D"] = {key: morans_i(obs[key] - 3 * resid_models["D"][key], w250, 999, seed) for key in ("ka", "kabc")}

    # 2. block bootstrap vs iid, per scenario (icd basis)
    events_by_target = {}
    for tname, sev in (("KA", ("K", "A")), ("KABC", ("K", "A", "B", "C"))):
        events_by_target[tname] = [None if c.get("site_id") is None else str(c["site_id"])
                                   for c in test_crashes if c["in_analysis_area"] and c["severity"] in sev]
    rows, pvals = [], []
    for (tname, scen, basis), m in masks.items():
        if basis != "icd_250ft":
            continue
        ev = events_by_target[tname]
        methods = {"A": hin, **{k: m[k] for k in ("B", "C", "D")}}
        hit = np.column_stack([event_hits(ev, ids[methods[k]]) for k in "ABCD"])
        idd = iid_draws(hit, R, seed)
        bdd, nb = block_bootstrap(hit, block_ids(ev, cell), R, seed)
        for a, b in (("D", "A"), ("D", "C"), ("D", "B")):
            ia, ib = "ABCD".index(a), "ABCD".index(b)
            d_i, d_b = idd[:, ia] - idd[:, ib], bdd[:, ia] - bdd[:, ib]
            point = float(hit[:, ia].mean() - hit[:, ib].mean())
            lo_i, hi_i = ci(d_i)
            lo_b, hi_b = ci(d_b)
            rows.append({"target": tname, "scenario": scen, "pair": f"{a}-{b}", "difference": point,
                         "iid_ci": [lo_i, hi_i], "iid_width": hi_i - lo_i,
                         "block_ci": [lo_b, hi_b], "block_width": hi_b - lo_b, "blocks": int(nb),
                         "p_iid": p_two_sided(d_i), "p_block": p_two_sided(d_b)})
            pvals.append(rows[-1]["p_iid"])
    adj_iid = holm(pvals)
    adj_blk = holm([r["p_block"] for r in rows])
    for r, a, b in zip(rows, adj_iid, adj_blk):
        r["holm_p_iid"], r["holm_p_block"] = float(a), float(b)
    res["block_bootstrap"] = {"cell_m": 1000, "unit": "1 km grid cell; each unmatched crash is its own block",
                              "resamples": R, "comparisons": len(rows), "rows": rows}

    # 3. capture-curve AUC (1-30% of length), B, C, D
    res["capture_curve_auc"] = {}
    for tname in ("KA", "KABC"):
        ev = events_by_target[tname]
        index_ev = {}
        hits = {}
        for m in ("B", "C", "D"):
            inside = curve_positions(rank_by_method[tname][m], lengths)  # sites x shares
            hits[m] = np.array([inside[index[s]] if s is not None else np.zeros(len(AUC_GRID), bool) for s in ev])
        del index_ev
        res["capture_curve_auc"][tname] = curve_auc(hits, R, seed)

    # 4. agreement at 11% (KA)
    m11 = masks[("KA", "11pct", "icd_250ft")]
    res["agreement_11pct_ka"] = {
        "jaccard": {"A-C": jaccard(hin, m11["C"]), "A-D": jaccard(hin, m11["D"]), "C-D": jaccard(m11["C"], m11["D"]),
                    "B-C": jaccard(m11["B"], m11["C"])},
        "kendall_tau_C_D_ranks": kendall(rank_by_method["KA"]["C"], rank_by_method["KA"]["D"]),
        "kendall_tau_B_C_ranks": kendall(rank_by_method["KA"]["B"], rank_by_method["KA"]["C"])}
    return res


def diagnostics_section(d):
    L = ["### Post-hoc spatial diagnostics (not used for selection)", "",
         "Run after alpha and h were frozen; they describe the result and change none of it.", "",
         "**Spatial autocorrelation of C's 2023-2025 residuals** (observed minus 3 x annual prediction, W = row-normalized, h = 250 m, "
         "999 permutations). If the premise of D holds, C's residuals should cluster along corridors (I well above 0).", "",
         "| Residual | Model | Moran's I | Permutation z | p (two-sided) |", "|---|---|---|---|---|"]
    for model, key in (("C", "morans_i"), ("D", "morans_i_D")):
        for t in ("ka", "kabc"):
            m = d[key][t]
            L.append(f"| {t.upper()} | {model} | {m['I']:+.4f} | {m['z']:+.2f} | {m['p_two_sided']:.3f} |")
    bb = d["block_bootstrap"]
    L += ["", f"**Spatial block bootstrap vs crash-level bootstrap** ({bb['unit']}; {bb['resamples']} resamples). "
          "CI width of the paired difference, and Holm-adjusted p-values across all "
          f"{bb['comparisons']} D comparisons (two-sided bootstrap p).", "",
          "| Target | Budget | Pair | Diff | iid width | block width | blocks | Holm p (iid) | Holm p (block) |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in bb["rows"]:
        if r["scenario"] in ("11pct", "hin_share", "20pct"):
            L.append(f"| {r['target']} | {r['scenario']} | {r['pair']} | {r['difference']:+.3f} | {r['iid_width']:.3f} | "
                     f"{r['block_width']:.3f} | {r['blocks']} | {r['holm_p_iid']:.3f} | {r['holm_p_block']:.3f} |")
    wider = float(np.mean([r["block_width"] > r["iid_width"] for r in bb["rows"]]))
    L += ["", f"Block intervals are wider than crash-level intervals in {wider:.0%} of the {bb['comparisons']} comparisons. "
          "All rows are in `spatial_diagnostics.json`.", "",
          "**Capture-curve AUC** (mean capture over 1-30% of length; A is a single point and has no curve):", "",
          "| Target | B | C | D | D-C | D-B | C-B |", "|---|---|---|---|---|---|---|"]
    for t in ("KA", "KABC"):
        a = d["capture_curve_auc"][t]
        cells = [f"{a['methods'][m]['auc']:.3f} [{a['methods'][m]['ci_low']:.3f}, {a['methods'][m]['ci_high']:.3f}]" for m in "BCD"]
        diffs = [f"{a['differences'][k]['difference']:+.3f} [{a['differences'][k]['ci_low']:+.3f}, {a['differences'][k]['ci_high']:+.3f}]"
                 for k in ("D-C", "D-B", "C-B")]
        L.append(f"| {t} | " + " | ".join(cells + diffs) + " |")
    ag = d["agreement_11pct_ka"]
    L += ["", "**Agreement at 11% (K+A):** Jaccard of flagged sets " + ", ".join(f"{k} {v:.3f}" for k, v in ag["jaccard"].items()) +
          f"; Kendall tau of full rankings C vs D {ag['kendall_tau_C_D_ranks']:+.3f}, B vs C {ag['kendall_tau_B_C_ranks']:+.3f}.", ""]
    return L
