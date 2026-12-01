"""Method D, Network-Smoothed Empirical Bayes (NS-EB): post-hoc extension of method C.

    N~_i = alpha * N_i + (1 - alpha) * sum_j w_ij * N_j

N_i is method C's annual EB count (all crashes, before the severity shares). w_ij = exp(-d_ij / h)
over the 250 m neighbor pairs (centre-to-centre distance in EPSG:32614 meters), row-normalized.
The smoothed count is turned into K+A per mile per year with C's severity shares and the same
lengths. alpha and h are chosen ONLY on a rolling-origin backtest on pre-2023 data.

    cd ATSC && DATABASE_URL=... python -m S2_Risk_Model_Backtest.nseb \
        --config S2_Risk_Model_Backtest/config/citywide_v1_2_nseb.json --run-id s2-citywide-v1.2-nseb

Methods A, B, C and the primary config are not changed; this module only reads them. It never
writes integration/artifacts/LATEST, and never touches the v1.1 run folder.
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

try:
    from .artifacts import file_hash, json_hash, validate_run_id, write_json
    from .ranking import flag_by_length, rank_sites
except ImportError:
    from artifacts import file_hash, json_hash, validate_run_id, write_json
    from ranking import flag_by_length, rank_sites

D_LABEL = ("post-hoc extension, hyperparameters selected on pre-2023 rolling origin; "
           "not the FSR primary method")
D_NAME = "NS-EB"
TARGET_SEVERITIES = {"KA": ("K", "A"), "KABC": ("K", "A", "B", "C")}


# ---------- graph ----------
def distance_matrix(xy, radius_m):
    """Symmetric sparse matrix of centre distances (m) for site pairs within radius_m, no self pairs.

    This is the same pair set as panel.neighbor_matrix (cKDTree.query_pairs on x_m, y_m).
    Intersections have no special link rule: they connect to every site whose centre lies within
    radius_m, which includes their approach segments (centres about 80 m from the node for a
    0.1 mi segment) and the segments beyond. No road topology is used.
    """
    from scipy.sparse import coo_matrix
    from scipy.spatial import cKDTree
    xy = np.asarray(xy, float)
    tree = cKDTree(xy)
    pairs = tree.query_pairs(radius_m, output_type="ndarray")
    n = len(xy)
    if len(pairs) == 0:
        return coo_matrix((n, n)).tocsr(), 0
    d = np.linalg.norm(xy[pairs[:, 0]] - xy[pairs[:, 1]], axis=1)
    i = np.concatenate([pairs[:, 0], pairs[:, 1]])
    j = np.concatenate([pairs[:, 1], pairs[:, 0]])
    # Distances can be exactly 0 (stacked centres); keep them as stored entries with a tiny floor
    # so they stay in the sparsity pattern.
    v = np.concatenate([d, d]) + 1e-9
    return coo_matrix((v, (i, j)), shape=(n, n)).tocsr(), len(pairs)


def adjacency(dist, h):
    """Row-normalized CSR weights w_ij = exp(-d_ij / h) / sum_k exp(-d_ik / h). Isolated rows stay zero."""
    from scipy.sparse import diags
    if h <= 0:
        raise ValueError("h must be positive")
    w = dist.copy().tocsr()
    w.data = np.exp(-w.data / h)
    s = np.asarray(w.sum(axis=1)).ravel()
    inv = np.divide(1.0, s, out=np.zeros_like(s), where=s > 0)
    return (diags(inv) @ w).tocsr()


def smooth(n_eb, w, alpha):
    """N~ = alpha N + (1 - alpha) W N. Sites without neighbors keep N. alpha = 1 returns N unchanged."""
    n = np.asarray(n_eb, float)
    if not 0 < alpha <= 1:
        raise ValueError("alpha must be in (0, 1]")
    if alpha == 1:
        return n.copy()
    out = alpha * n + (1 - alpha) * (w @ n)
    isolated = np.asarray(w.sum(axis=1)).ravel() == 0
    out[isolated] = n[isolated]
    return out


# ---------- gate, scoring ----------
def fold_gate(crash_dates, cutoff):
    """Refuse any history/label record dated after the fold cutoff (applies to every fold)."""
    import pandas as pd
    d = pd.to_datetime(pd.Series(list(crash_dates)))
    if len(d) and d.max() > pd.Timestamp(cutoff):
        raise ValueError(f"leakage: record dated {d.max().date()} after fold cutoff {cutoff}")
    return int(len(d))


def fold_rows(crashes, cut):
    """History/label rows a fold may see: crash year <= cut. Gate runs on the kept rows. Returns (rows, n_excluded)."""
    rows = crashes[crashes.year <= cut]
    fold_gate(rows["date"], f"{cut}-12-31")
    return rows, int(len(crashes) - len(rows))


def capture(flagged_ids, event_sites):
    """Share of events (site id or None) on flagged sites; None never counts."""
    if not len(event_sites):
        raise ValueError("no events to score")
    f = set(flagged_ids)
    return sum(s is not None and s in f for s in event_sites) / len(event_sites)


def score_rates(site_ids_int, rate, lengths, share):
    """Rank by rate and flag the top whole-site prefix closest to `share` of network length."""
    rank = rank_sites(site_ids_int, rate)
    return rank, flag_by_length(rank, lengths, share=share, tolerance=None, allow_zero_lengths=True)


def select_best(results):
    """results: list of dicts with alpha, h, mean_capture. Best mean; ties -> larger alpha, then smaller h."""
    return sorted(results, key=lambda r: (-round(r["mean_capture"], 12), -r["alpha"], r["h"]))[0]


def contiguity(mask, dist, lengths):
    """Contiguous flagged corridors: connected components of flagged sites on the 250 m graph."""
    from scipy.sparse.csgraph import connected_components
    idx = np.flatnonzero(mask)
    if len(idx) == 0:
        return {"corridors": 0, "mean_length_mi": 0.0, "mean_sites": 0.0, "singletons": 0,
                "largest_length_mi": 0.0, "flagged_miles": 0.0}
    sub = dist[idx][:, idx]
    k, lab = connected_components(sub, directed=False)
    miles = np.bincount(lab, weights=np.asarray(lengths, float)[idx], minlength=k)
    counts = np.bincount(lab, minlength=k)
    return {"corridors": int(k), "mean_length_mi": float(miles.mean()), "mean_sites": float(counts.mean()),
            "singletons": int((counts == 1).sum()), "largest_length_mi": float(miles.max()),
            "flagged_miles": float(miles.sum())}


def rank_hash(site_ids, rate, rank, flagged):
    rows = [{"site_id": str(s), "rank": int(r), "fsi_rate": round(float(x), 6), "flagged": bool(f)}
            for s, x, r, f in zip(site_ids, rate, rank, flagged)]
    return json_hash(rows)


# ---------- C pieces per fold ----------
def c_components(panel, label_years, predict_year, cfg, sites):
    """C's annual EB count N_i and severity shares for `predict_year`, fitted on label_years only."""
    import pandas as pd
    try:
        from .citywide_models import Encoder, eb_annual, fit_mleb, fit_share, predict_lgb, predict_share
    except ImportError:
        from citywide_models import Encoder, eb_annual, fit_mleb, fit_share, predict_lgb, predict_share
    enc = Encoder().fit(panel)
    parts = []
    for kind in ("segment", "intersection"):
        p = panel[panel.site_type == kind]
        train = p[p.year.isin(label_years) & p.labeled]
        if train.year.nunique() < 2:
            raise ValueError("a fold needs at least two label years")
        fut = p[p.year == predict_year].reset_index(drop=True)
        if not (fut["hist_max_date"].dropna() < np.datetime64(f"{predict_year}-01-01")).all():
            raise ValueError("leakage: prediction-year history reaches the prediction year")
        me = fit_mleb(train, kind, cfg, enc)
        s1 = fit_share(train, kind, "y_kabc", "y_tot", "kabc_5y", "tot_5y")
        s2 = fit_share(train, kind, "y_ka", "y_kabc", "ka_5y", "kabc_5y")
        n_eb, _ = eb_annual(predict_lgb(me, enc, fut), fut, "tot_5y", me["k"])
        parts.append(pd.DataFrame({"site_id": fut.site_id.astype(str), "n_eb": n_eb,
                                   "p_kabc": predict_share(s1, fut, cfg["sev_prior_m"]),
                                   "p_ka": predict_share(s2, fut, cfg["sev_prior_m"])}))
    out = pd.concat(parts).set_index("site_id").reindex(sites.site_id.astype(str))
    if out.isna().any().any():
        raise ValueError("fold predictions miss sites")
    return out


def shares_from_fits(fits, rows, sites, cfg):
    """C's severity shares P(KABC|crash), P(KA|KABC) per site, from the fitted models of fit_predict."""
    import pandas as pd
    try:
        from .citywide_models import predict_share
    except ImportError:
        from citywide_models import predict_share
    parts = []
    for kind in ("segment", "intersection"):
        F = fits[kind][0]
        fut = rows[kind]
        parts.append(pd.DataFrame({"site_id": fut.site_id.astype(str).to_numpy(),
                                   "p_kabc": predict_share(F["s1"], fut, cfg["sev_prior_m"]),
                                   "p_ka": predict_share(F["s2"], fut, cfg["sev_prior_m"])}))
    out = pd.concat(parts).set_index("site_id").reindex(sites.site_id.astype(str))
    return out["p_kabc"].to_numpy(), out["p_ka"].to_numpy()


def ns_eb(n_eb, p_kabc, p_ka, w, alpha):
    """Smoothed count and the K+A / KABC annual counts built from it with C's severity shares."""
    nt = smooth(n_eb, w, alpha)
    kabc = nt * p_kabc
    return {"n_tilde": nt, "kabc": kabc, "ka": kabc * p_ka}  # same operation order as method C


def rolling_origin(static_sites, crashes, panel_builder, cfg, grid_alpha, grid_h, dist, folds, log):
    """Fit C on data through each fold cutoff, score every (alpha, h) on the next year's K+A crashes."""
    lengths = static_sites["risk_length_mi"].to_numpy(float)
    ids = static_sites["site_id"].astype(str).to_numpy()
    ids_int = static_sites["site_id"].astype(int).to_numpy()
    w_by_h = {h: adjacency(dist, h) for h in grid_h}
    fold_out = []
    for f in folds:
        cut, first = int(f["cutoff"]), int(f["first_label_year"])
        cutoff = f"{cut}-12-31"
        fit_rows, n_excluded = fold_rows(crashes, cut)
        gate_n = int(len(fit_rows))
        labels = list(range(first, cut + 1))
        panel = panel_builder(fit_rows, labels + [cut + 1], cutoff)
        t0 = time.monotonic()
        comp = c_components(panel, labels, cut + 1, cfg, static_sites)
        ev = crashes[(crashes.year == cut + 1) & (crashes.ka == 1)]
        events = [str(s) for s in ev.site_id]
        rec = {"cutoff": cutoff, "test_year": cut + 1, "label_years": labels, "history_rows": gate_n, "crashes_after_cutoff_excluded": n_excluded,
               "test_ka_crashes": len(events), "fit_seconds": round(time.monotonic() - t0, 1), "points": []}
        for alpha, h in itertools.product(grid_alpha, grid_h):
            r = ns_eb(comp.n_eb.to_numpy(), comp.p_kabc.to_numpy(), comp.p_ka.to_numpy(), w_by_h[h], alpha)
            rank, mask = score_rates(ids_int, r["ka"] / lengths, lengths, cfg["flag_share"])
            rec["points"].append({"alpha": alpha, "h": h, "capture": capture(ids[mask], events),
                                  "flagged_share": float(lengths[mask].sum() / lengths.sum())})
        rank, mask = score_rates(ids_int, comp.n_eb.to_numpy() * comp.p_kabc.to_numpy() * comp.p_ka.to_numpy() / lengths,
                                 lengths, cfg["flag_share"])
        rec["method_c"] = {"capture": capture(ids[mask], events), "flagged_share": float(lengths[mask].sum() / lengths.sum())}
        log("fold_done", cutoff=cutoff, test_year=cut + 1, test_ka=len(events), c_capture=rec["method_c"]["capture"],
            seconds=rec["fit_seconds"])
        fold_out.append(rec)
    grid = []
    for k, (alpha, h) in enumerate(itertools.product(grid_alpha, grid_h)):
        caps = [r["points"][k]["capture"] for r in fold_out]
        grid.append({"alpha": alpha, "h": h, "fold_capture": caps, "mean_capture": float(np.mean(caps))})
    c_caps = [r["method_c"]["capture"] for r in fold_out]
    return {"folds": fold_out, "grid": grid, "best": select_best(grid),
            "method_c": {"fold_capture": c_caps, "mean_capture": float(np.mean(c_caps))}}


# ---------- final evaluation (mirrors citywide.evaluate; adds D) ----------
def evaluate_d(sites, preds, test_crashes, cfg):
    """Scenarios and paired bootstrap for A, B, C, D. preds: {"SPF+EB","ML-EB","NS-EB"} -> {"ka","kabc"}."""
    try:
        from .backtest import bootstrap_capture
    except ImportError:
        from backtest import bootstrap_capture
    ids = sites["site_id"].astype(str).to_numpy()
    ids_int = sites["site_id"].astype(int).to_numpy()
    seg = (sites["site_type"] == "segment").to_numpy()
    hin = sites["in_hin"].astype(bool).to_numpy()
    basis = {"icd_250ft": sites["risk_length_mi"].to_numpy(float),
             "s1_zero_length": sites["network_length_mi"].to_numpy(float)}
    names = {"B": cfg["method_b"], "C": cfg["primary_c"], "D": D_NAME}
    pairs = [("D", "A"), ("D", "C"), ("D", "B"), ("C", "B")]
    R, seed = cfg["bootstrap_resamples"], cfg["seed"]
    out = {"bootstrap": {"resamples": R, "seed": seed, "unit": "individual test crash (paired across methods)"},
           "method_names": {"A": "HIN", "B": "SPF+EB", "C": "ML-EB", "D": f"NS-EB ({D_LABEL})"}, "targets": {}}
    rank_cache = {}
    for tname, sev in TARGET_SEVERITIES.items():
        key = "ka" if tname == "KA" else "kabc"
        ranks = {n: rank_sites(ids_int, preds[m][key] / basis["icd_250ft"]) for n, m in names.items()}
        rank_cache[tname] = ranks
        scenarios = []

        def run(label, basis_name, masks, requested):
            L = basis[basis_name]
            flagged = {"A": set(ids[hin])}
            details = {"A": {"flagged_miles": float(L[hin].sum()), "flagged_share": float(L[hin].sum() / L.sum()),
                             "flagged_sites": int(hin.sum())}}
            for n, mask in masks.items():
                flagged[n] = set(ids[mask])
                details[n] = {"flagged_miles": float(L[mask].sum()), "flagged_share": float(L[mask].sum() / L.sum()),
                              "flagged_sites": int(mask.sum()), "flagged_segments": int((mask & seg).sum()),
                              "flagged_intersections": int((mask & ~seg).sum())}
            rep = bootstrap_capture(test_crashes, flagged, R, seed, severities=sev, pairs=pairs)
            for n, d in details.items():
                rep["methods"][n].update(d)
            rep.update({"scenario": label, "length_basis": basis_name, "requested_share": requested})
            rep["_masks"] = masks
            scenarios.append(rep)

        for basis_name in ("icd_250ft", "s1_zero_length"):
            L = basis[basis_name]
            hin_share = float(L[hin].sum() / L.sum())
            shares = [*cfg["shares"], hin_share] if basis_name == "icd_250ft" else [cfg["flag_share"], hin_share]
            for share in shares:
                tol = cfg["flag_tolerance"] if share == cfg["flag_share"] else None
                masks = {n: flag_by_length(r, L, share=share, tolerance=tol, allow_zero_lengths=True) for n, r in ranks.items()}
                run("hin_share" if share == hin_share else f"{round(share * 100)}pct", basis_name, masks, share)
        seg_len = basis["icd_250ft"][seg]
        seg_share = float(seg_len[hin[seg]].sum() / seg_len.sum())
        n_int = int((hin & ~seg).sum())
        masks = {}
        for n, m in names.items():
            mk = np.zeros(len(ids), bool)
            seg_rank = rank_sites(ids_int[seg], (preds[m][key] / basis["icd_250ft"])[seg])
            mk[np.flatnonzero(seg)] = flag_by_length(seg_rank, seg_len, share=seg_share, tolerance=None)
            int_rank = rank_sites(ids_int[~seg], preds[m][key][~seg])
            mk[np.flatnonzero(~seg)[int_rank <= n_int]] = True
            masks[n] = mk
        run("hin_matched_counts", "icd_250ft", masks, None)
        out["targets"][tname] = scenarios
    for n in ("B", "C", "D"):
        sc = next(s for s in out["targets"]["KA"] if s["scenario"] == "11pct" and s["length_basis"] == "icd_250ft")
        if abs(sc["methods"][n]["flagged_share"] - cfg["flag_share"]) > cfg["flag_tolerance"]:
            raise RuntimeError(f"flagged share outside 11% +/- 0.5% for method {n}")
    return out


def strip_masks(bt):
    masks = {t: {(s["scenario"], s["length_basis"]): s.pop("_masks") for s in sc} for t, sc in bt["targets"].items()}
    return bt, masks


def capture_curve(events, ids, rate, lengths, ids_int, shares):
    rank = rank_sites(ids_int, rate)
    order = np.argsort(rank)
    cum = np.cumsum(lengths[order]) / lengths.sum()
    pos = {sid: i for i, sid in enumerate(ids[order])}
    cap_pos = np.array([pos[s] if s is not None and s in pos else -1 for s in events])
    out = []
    for sh in shares:
        n = int(np.searchsorted(cum, sh, side="right"))
        out.append(float(((cap_pos >= 0) & (cap_pos < n)).sum() / len(events)))
    return out


def figure(path, bt, sites, preds, test_crashes, cfg):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ids = sites["site_id"].astype(str).to_numpy()
    ids_int = sites["site_id"].astype(int).to_numpy()
    L = sites["risk_length_mi"].to_numpy(float)
    colors = {"A": "#6b7280", "B": "#2563eb", "C": "#dc2626", "D": "#059669"}
    labels = {"A": "A: HIN", "B": "B: SPF+EB", "C": "C: ML-EB", "D": "D: NS-EB (post-hoc)"}
    shares = np.linspace(0.01, 0.30, 59)
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.4))
    for ax, tname in zip(axes, ("KA", "KABC")):
        key = tname.lower()
        events = [None if c.get("site_id") is None else str(c["site_id"]) for c in test_crashes
                  if c["in_analysis_area"] and c["severity"] in TARGET_SEVERITIES[tname]]
        for n, m in (("B", "SPF+EB"), ("C", "ML-EB"), ("D", D_NAME)):
            ax.plot(shares, capture_curve(events, ids, preds[m][key] / L, L, ids_int, shares), color=colors[n], label=labels[n])
        sc = [s for s in bt["targets"][tname] if s["length_basis"] == "icd_250ft" and s["scenario"] == "hin_share"][0]
        a = sc["methods"]["A"]
        ax.errorbar([a["flagged_share"]], [a["capture"]], yerr=[[a["capture"] - a["ci_low"]], [a["ci_high"] - a["capture"]]],
                    marker="s", color=colors["A"], capsize=3, linestyle="none", label=labels["A"])
        ax.axvline(0.11, color="#9ca3af", linestyle=":", linewidth=1)
        ax.set_xlabel("share of network length flagged (intersections 250 ft)")
        ax.set_ylabel(f"share of 2023-2025 {tname} crashes captured")
        ax.set_ylim(0, 1)
        ax.grid(alpha=0.3)
        ax.set_title(f"{tname} capture vs length share")
        ax.legend(fontsize=8, loc="lower right")
    fig.suptitle("D is a post-hoc extension, hyperparameters selected on pre-2023 rolling origin; not the FSR primary method",
                 fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


# ---------- model card ----------
def fmt_cap(m):
    return f"{m['capture']:.3f} [{m['ci_low']:.3f}, {m['ci_high']:.3f}]"


def fmt_diff(d):
    return f"{d['difference']:+.3f} [{d['ci_low']:+.3f}, {d['ci_high']:+.3f}]"


def section_d(sel, ro, bt, cont, grid_alpha, grid_h, info, diag=None):
    best = sel
    lines = ["## Method D (NS-EB)", "", f"**{D_LABEL}.**", "",
             "Network-Smoothed Empirical Bayes borrows strength from neighbouring sites on the road graph. "
             "Let N_i be method C's annual EB count for all crashes (the EB blend, before the severity shares) and "
             "d_ij the centre-to-centre distance in meters (EPSG:32614) between sites i and j that are within 250 m "
             "(`neighbor_pairs_250m`). Then", "",
             "    w_ij = exp(-d_ij / h) / sum_k exp(-d_ik / h)        (row-normalized, no self loops)",
             "    N~_i = alpha * N_i + (1 - alpha) * sum_j w_ij * N_j",
             "    fsi_rate_i = N~_i * P(KABC|crash)_i * P(KA|KABC)_i / length_i", "",
             "Smoothing is on expected crash counts; C's own severity shares and the same lengths (intersections 0.0473 mi) "
             "turn the result into K+A per mile per year. alpha = 1 returns C exactly.", "",
             f"- Graph: {info['sites']} sites, {info['pairs']} undirected pairs within 250 m, stored as scipy CSR. "
             f"{info['isolated']} sites have no neighbor within 250 m and keep N~ = N. Intersections have no special link rule: "
             "they connect to every site (segment or intersection) whose centre is within 250 m, which includes their approach "
             "segments; no road topology is used. Smoothing therefore mixes counts of 0.1 mi segments with counts of intersections.",
             "- With a 250 m cutoff, h = 500 m weights are nearly uniform over the neighbors (exp(-d/500) is 0.6 to 1 for d <= 250 m); "
             "h = 100 m favours the closest neighbors.",
             f"- Grid: alpha in {grid_alpha}, h in {grid_h} m. Selection rule: best mean K+A capture at 11% of length over the three "
             "rolling-origin folds below (ties: larger alpha, then smaller h). No 2023-2025 data was used to choose.",
             f"- **Selected: alpha = {best['alpha']}, h = {best['h']} m** (mean fold capture {best['mean_capture']:.3f}; "
             f"C on the same folds {ro['method_c']['mean_capture']:.3f}).", "",
             *verdict(bt, ro, cont),
             "### Rolling-origin selection (pre-2023 only)", "",
             "Fold k: C is refitted with label years ending at the cutoff and crash history through the cutoff, "
             "then scored on the next year's matched K+A crashes. The leakage gate (no crash row dated after the cutoff) runs in every fold.", "",
             "| Fold | Fit through | Label years | Test year | Test K+A crashes (matched) | C capture |", "|---|---|---|---|---|---|"]
    for i, f in enumerate(ro["folds"], 1):
        lines.append(f"| {i} | {f['cutoff']} | {f['label_years'][0]}-{f['label_years'][-1]} | {f['test_year']} | "
                     f"{f['test_ka_crashes']} | {f['method_c']['capture']:.3f} |")
    lines += ["", "| alpha | h (m) | Fold 1 | Fold 2 | Fold 3 | Mean |", "|---|---|---|---|---|---|"]
    for g in sorted(ro["grid"], key=lambda r: (r["alpha"], r["h"])):
        mark = " **(selected)**" if (g["alpha"], g["h"]) == (best["alpha"], best["h"]) else ""
        lines.append(f"| {g['alpha']} | {g['h']} | " + " | ".join(f"{c:.3f}" for c in g["fold_capture"]) +
                     f" | {g['mean_capture']:.3f}{mark} |")
    lines += ["", "Fold caveats: (1) fold 1 uses label years 2018-2019 (not 2019 alone) because C needs two label years "
              "(one held out for k and early stopping); (2) the static features are single vintages (TxDOT inventory 2019, "
              "available 2021-08-06; OSM and network 2022-12-31) because S1 holds no earlier vintage, so the static-feature "
              "part of the leakage gate cannot be satisfied for the 2019-2021 cutoffs; only crash history and labels are cut "
              "at each fold's date; (3) fold crashes are the matched crashes in the analysis area, so the denominator is matched "
              "K+A crashes only (the same for every grid point); (4) one fold has only a few dozen K+A crashes, so the "
              "selection is noisy.", "",
              "### Final backtest on 2023-2025 (D frozen at the selected values, run once)", "",
              f"1,000 paired crash-level bootstrap resamples, seed {bt['bootstrap']['seed']}. Capture with 95% CI; "
              "differences are paired.", "",
              "| Target | Budget | A | B | C | D | D-A | D-C | D-B |", "|---|---|---|---|---|---|---|---|---|"]
    for tname in ("KA", "KABC"):
        for scen in ("5pct", "11pct", "20pct", "hin_share", "hin_matched_counts"):
            s = next(x for x in bt["targets"][tname] if x["scenario"] == scen and x["length_basis"] == "icd_250ft")
            lines.append(f"| {tname} | {scen} | " + " | ".join(fmt_cap(s["methods"][m]) for m in "ABCD") + " | " +
                         " | ".join(fmt_diff(s["differences"][k]) for k in ("D-A", "D-C", "D-B")) + " |")
    lines += ["", "Flagged length share of D, 11% budget: " + ", ".join(
        f"{t} {next(x for x in bt['targets'][t] if x['scenario'] == '11pct' and x['length_basis'] == 'icd_250ft')['methods']['D']['flagged_share']:.4f}"
        for t in ('KA', 'KABC')) + ".", "",
        "### Contiguity diagnostic (K+A rankings, icd_250ft lengths)", "",
        "Flagged sites are joined when their centres are within 250 m; a corridor is a connected component. "
        "Caveat: parallel roads within 250 m merge into one corridor, and a skipped site (about 320 m between centres of "
        "segments two apart) breaks one.", "",
        "| Budget | Method | Flagged sites | Corridors | Mean corridor length (mi) | Mean sites per corridor | Singletons | Longest (mi) |",
        "|---|---|---|---|---|---|---|---|"]
    for scen in ("11pct", "hin_share"):
        for m in "ABCD":
            c = cont[scen][m]
            lines.append(f"| {scen} | {m} | {c['flagged_sites']} | {c['corridors']} | {c['mean_length_mi']:.3f} | "
                         f"{c['mean_sites']:.2f} | {c['singletons']} | {c['largest_length_mi']:.2f} |")
    lines += ["", "![capture vs length share](capture_vs_share_nseb.png)", ""]
    if diag is not None:
        try:
            from .spatial_diagnostics import diagnostics_section
        except ImportError:
            from spatial_diagnostics import diagnostics_section
        lines += diagnostics_section(diag)
    return lines


def verdict(bt, ro, cont):
    """Plain-language verdict computed from the results (so a rerun regenerates it)."""
    def sc(t, scen):
        return next(x for x in bt["targets"][t] if x["scenario"] == scen and x["length_basis"] == "icd_250ft")

    def sig(d):
        return "better" if d["ci_low"] > 0 else "worse" if d["ci_high"] < 0 else "not significant"
    scens = ("5pct", "11pct", "20pct", "hin_share", "hin_matched_counts")
    n = len(scens) * 2
    cnt = {k: {"better": 0, "worse": 0, "not significant": 0} for k in ("D-A", "D-C")}
    for t in ("KA", "KABC"):
        for scen in scens:
            for k in cnt:
                cnt[k][sig(sc(t, scen)["differences"][k])] += 1
    ka, hs = sc("KA", "11pct"), sc("KA", "hin_share")
    beats_c = ka["differences"]["D-C"]["ci_low"] > 0
    beats_a = ka["differences"]["D-A"]["ci_low"] > 0
    head = ("D beats C" if beats_c else "D does not beat C") + " and " + ("beats A" if beats_a else "does not beat A")
    cm = ro["method_c"]["mean_capture"]
    return [f"**Verdict on D ({head} at the FSR primary budget).** At 11% on K+A, D captures {ka['methods']['D']['capture']:.3f} "
            f"vs C {ka['methods']['C']['capture']:.3f} and A {ka['methods']['A']['capture']:.3f} "
            f"(D-C {fmt_diff(ka['differences']['D-C'])}, D-A {fmt_diff(ka['differences']['D-A'])}). "
            f"At the HIN's equal length D captures {hs['methods']['D']['capture']:.3f} "
            f"(D-C {fmt_diff(hs['differences']['D-C'])}, D-A {fmt_diff(hs['differences']['D-A'])}). "
            f"Across the {n} target x budget rows, D-C is better in {cnt['D-C']['better']}, worse in {cnt['D-C']['worse']}, "
            f"not significant in {cnt['D-C']['not significant']}; D-A is better in {cnt['D-A']['better']}, worse in {cnt['D-A']['worse']}, "
            f"not significant in {cnt['D-A']['not significant']}. "
            f"On the rolling-origin folds C averaged {cm:.3f} and the selected D {ro['best']['mean_capture']:.3f}. "
            f"Contiguity at 11%: D {cont['11pct']['D']['corridors']} corridors, C {cont['11pct']['C']['corridors']}, "
            f"B {cont['11pct']['B']['corridors']}, HIN {cont['11pct']['A']['corridors']}.", ""]


def equal_length_paragraph(bt):
    def g(t, scen):
        return next(x for x in bt["targets"][t] if x["scenario"] == scen and x["length_basis"] == "icd_250ft")
    ka, kabc = g("KA", "hin_share"), g("KABC", "hin_share")
    share = ka["methods"]["A"]["flagged_share"]

    def part(s, t):
        m, d = s["methods"], s["differences"]
        return (f"{t}: A {m['A']['capture']:.3f}, B {m['B']['capture']:.3f} (B-A {fmt_diff(d['B-A'])}), "
                f"C {m['C']['capture']:.3f} (C-A {fmt_diff(d['C-A'])}), "
                f"D {m['D']['capture']:.3f} (D-A {fmt_diff(d['D-A'])})")
    return ["**Equal-length comparison.** The FSR-required primary result stays the 11% row. The HIN covers "
            f"{share:.4f} of network length, so the fairest like-for-like row gives B, C and D the same length (`hin_share`). "
            f"At that length, {part(ka, 'K+A')}; {part(kabc, 'K+A+B+C')}. "
            "Intervals are 95% paired bootstrap CIs. Results that favour the HIN stay in the tables above and below.", ""]


def build_card(v1_1_card, run_id, sel, ro, bt, cont, grid_alpha, grid_h, info, extra_facts, diag=None):
    text = v1_1_card.replace("# Model card: s2-citywide-v1.1-2026-11-08",
                             f"# Model card: {run_id}\n\nThis run extends v1.1 with post-hoc Method D (NS-EB). Methods A, B, C and the "
                             "primary config are unchanged; the A/B/C rows below are the v1.1 results, reproduced bit-for-bit in this run.", 1)
    marker = "Primary (KA, 11%):"
    head, _, tail = text.partition(marker)
    tail_lines = (marker + tail).split("\n")
    # Insert the equal-length paragraph right after the primary line.
    idx = next(i for i, l in enumerate(tail_lines) if l.startswith(marker))
    tail_lines[idx + 1:idx + 1] = [""] + equal_length_paragraph(bt)
    text = head + "\n".join(tail_lines)
    text = text.replace("## Calibration (2023-2025, matched crashes)",
                        "\n".join(section_d(sel, ro, bt, cont, grid_alpha, grid_h, info, diag) + extra_facts) +
                        "\n## Calibration (2023-2025, matched crashes; methods of v1.1)", 1)
    text = text.replace("## Run facts\n", "## Run facts (v1.1 reference run; BIT, forecast and timings below were NOT re-run in this run)\n", 1)
    return text


# ---------- runner ----------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out-root", default="integration/artifacts")
    ap.add_argument("--reference-run", default="integration/artifacts/s2-citywide-v1.1-2026-11-08")
    args = ap.parse_args(argv)
    started = time.monotonic()

    def log(event, **kw):
        print(json.dumps({"event": event, "t": round(time.monotonic() - started, 1), **kw}, default=str), flush=True)
    try:
        validate_run_id(args.run_id)
        try:
            from .citywide import evaluate as _unused, fit_predict, combine, git_commit, load_config, seeded_leakage_checks
            from .database import load_context, load_snapshot
            from .leakage import validate_snapshot
            from .panel import build_panel, crash_frame, static_frame
            from .train import normalize_snapshot
        except ImportError:
            from citywide import evaluate as _unused, fit_predict, combine, git_commit, load_config, seeded_leakage_checks
            from database import load_context, load_snapshot
            from leakage import validate_snapshot
            from panel import build_panel, crash_frame, static_frame
            from train import normalize_snapshot
        del _unused
        cfg = load_config(args.config)
        nc = cfg["nseb"]
        for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
            os.environ[name] = str(cfg["threads"])
        out = Path(args.out_root) / args.run_id
        if out.exists():
            raise FileExistsError(f"{out} exists; use a new run ID")
        db = cfg["database"]
        snapshot = load_snapshot(db, cfg["features"], cfg["history_start"], cfg["history_end"])
        gate = validate_snapshot(snapshot, cfg["features"], cfg["history_start"], cfg["history_end"])
        seeded = seeded_leakage_checks(snapshot, cfg["features"])
        if not all(c["detected"] for c in seeded):
            raise RuntimeError(f"leakage gate missed a seeded post-cutoff record: {seeded}")
        snapshot = normalize_snapshot(snapshot)
        cutoff = f"{cfg['history_end']}-12-31"
        ctx = load_context(db, cutoff)
        static = static_frame(snapshot, ctx)
        from scipy.sparse import csr_matrix
        dist, n_pairs = distance_matrix(static[["x_m", "y_m"]].to_numpy(float), cfg["neighbor_m"])
        nb = csr_matrix((np.ones_like(dist.data), dist.indices, dist.indptr), shape=dist.shape)
        sites = static[["site_id", "site_type", "risk_length_mi", "network_length_mi", "road_name", "in_hin"]].copy()
        crashes = crash_frame(ctx)
        log("setup_done", sites=len(sites), pairs=int(n_pairs), leakage_seeded_cases=len(seeded))

        def panel_builder(fit_rows, years, cut):
            return build_panel(static, fit_rows, years, cfg["history_start"], cfg["hist_years_long"], nb, cut)

        # ---- 1. selection on pre-2023 data only (no test-window crash is loaded into these frames) ----
        if crashes["date"].max() > np.datetime64(cutoff):
            raise ValueError("leakage: crashes after the 2022 cutoff in the selection context")
        ro = rolling_origin(sites, crashes, panel_builder, cfg, nc["alphas"], nc["hs"], dist, nc["folds"], log)
        sel = ro["best"]
        write_json_path = Path(args.out_root) / f".{args.run_id}.staging"
        if write_json_path.exists():
            shutil.rmtree(write_json_path)
        write_json_path.mkdir(parents=True)
        write_json(write_json_path / "nseb_rolling_origin.json",
                   {"label": D_LABEL, "grid_alpha": nc["alphas"], "grid_h": nc["hs"], **ro,
                    "selection_rule": "max mean K+A capture at 11% of length; ties -> larger alpha, then smaller h",
                    "selected_before_test_window_evaluation": True})
        log("selected", alpha=sel["alpha"], h=sel["h"], mean_capture=sel["mean_capture"],
            c_mean_capture=ro["method_c"]["mean_capture"])

        # ---- 2. frozen hyperparameters: standard 2022 backtest fit (identical to v1.1 for A, B, C) ----
        test_years = cfg["test_years"]
        label_bt = list(range(cfg["first_label_year"], cfg["history_end"] + 1))
        panel_bt = build_panel(static, crashes, label_bt + [test_years[0]], cfg["history_start"], cfg["hist_years_long"], nb, cutoff)
        _, fits, outs, rows = fit_predict(panel_bt, label_bt, test_years[0], cfg, log)
        preds, _ = combine(sites, outs, rows)
        c = preds["ML-EB"]
        w = adjacency(dist, sel["h"])
        p_kabc, p_ka = shares_from_fits(fits, rows, sites, cfg)
        d = ns_eb(c["n_eb"], p_kabc, p_ka, w, sel["alpha"])
        preds[D_NAME] = {"ka": d["ka"], "kabc": d["kabc"]}
        c1 = ns_eb(c["n_eb"], p_kabc, p_ka, w, 1.0)
        if not np.array_equal(c1["ka"], c["ka"]):
            raise RuntimeError("alpha=1 does not reproduce C")
        lengths = sites["risk_length_mi"].to_numpy(float)
        ids = sites["site_id"].astype(str).to_numpy()
        ids_int = sites["site_id"].astype(int).to_numpy()

        # ---- 3. one final evaluation ----
        bt = evaluate_d(sites, preds, snapshot["test_crashes"], cfg)
        bt, masks = strip_masks(bt)
        ref = json.loads((Path(args.reference_run) / "backtest.json").read_text())
        mism = []
        for t in ("KA", "KABC"):
            for s_new in bt["targets"][t]:
                s_old = next(x for x in ref["targets"][t] if x["scenario"] == s_new["scenario"] and x["length_basis"] == s_new["length_basis"])
                for m in "ABC":
                    for k in ("capture", "ci_low", "ci_high"):
                        if abs(s_new["methods"][m][k] - s_old["methods"][m][k]) > 1e-12:
                            mism.append((t, s_new["scenario"], m, k))
        if mism:
            raise RuntimeError(f"A/B/C do not reproduce v1.1 backtest.json: {mism[:5]}")
        log("abc_reproduce_v1_1", ok=True)
        rate_d = d["ka"] / lengths
        rank_d = rank_sites(ids_int, rate_d)
        flag_d = flag_by_length(rank_d, lengths, share=cfg["flag_share"], tolerance=cfg["flag_tolerance"], allow_zero_lengths=True)
        r_hash = rank_hash(ids, rate_d, rank_d, flag_d)
        # independent refit: the whole fit + smoothing again must give the same hash
        _, fits2, outs2, rows2 = fit_predict(panel_bt, label_bt, test_years[0], cfg, lambda *a, **k: None)
        preds2, _ = combine(sites, outs2, rows2)
        c2 = preds2["ML-EB"]
        q1, q2 = shares_from_fits(fits2, rows2, sites, cfg)
        d2 = ns_eb(c2["n_eb"], q1, q2, w, sel["alpha"])
        rate2 = d2["ka"] / lengths
        rank2 = rank_sites(ids_int, rate2)
        flag2 = flag_by_length(rank2, lengths, share=cfg["flag_share"], tolerance=cfg["flag_tolerance"], allow_zero_lengths=True)
        refit_ok = rank_hash(ids, rate2, rank2, flag2) == r_hash
        log("independent_refit", reproduced=refit_ok, ranking_hash=r_hash)

        # ---- 4. contiguity ----
        cont = {}
        for scen in ("11pct", "hin_share"):
            cont[scen] = {}
            for m in "ABCD":
                mk = np.zeros(len(ids), bool)
                mask = (sites["in_hin"].astype(bool).to_numpy() if m == "A" else masks["KA"][(scen, "icd_250ft")][m])
                mk[:] = mask
                cont[scen][m] = {**contiguity(mk, dist, lengths), "flagged_sites": int(mk.sum())}
        try:
            from .spatial_diagnostics import run_diagnostics
        except ImportError:
            from spatial_diagnostics import run_diagnostics
        all_masks = {(t, scen, basis): mm for t, d_ in masks.items() for (scen, basis), mm in d_.items()}
        ranks_by = {t: {n: rank_sites(ids_int, preds[m][t.lower()] / lengths)
                        for n, m in (("B", "SPF+EB"), ("C", "ML-EB"), ("D", D_NAME))} for t in ("KA", "KABC")}
        diag = run_diagnostics(sites, static[["x_m", "y_m"]].to_numpy(float), adjacency(dist, 250.0), ranks_by, all_masks,
                               snapshot["test_crashes"], preds,
                               {"C": {"ka": c["ka"], "kabc": c["kabc"]}, "D": {"ka": d["ka"], "kabc": d["kabc"]}}, cfg)
        log("diagnostics_done", morans_i_ka=diag["morans_i"]["ka"]["I"], p=diag["morans_i"]["ka"]["p_two_sided"])
        isolated = int((np.asarray(w.sum(axis=1)).ravel() == 0).sum())
        info = {"sites": len(sites), "pairs": int(n_pairs), "isolated": isolated}

        # ---- 5. outputs ----
        tmp = write_json_path
        write_json(tmp / "nseb_backtest.json", {"label": D_LABEL, "selected": {"alpha": sel["alpha"], "h": sel["h"]}, **bt})
        write_json(tmp / "nseb_contiguity.json", cont)
        write_json(tmp / "spatial_diagnostics.json", diag)
        import pandas as pd
        pd.DataFrame({"site_id": ids, "site_type": sites.site_type.to_numpy(), "length_mi": lengths.round(4),
                      "n_eb_c": c["n_eb"].round(8), "n_tilde": d["n_tilde"].round(8), "fsi_rate_d": rate_d.round(6),
                      "rank_d": rank_d, "flagged_d": flag_d,
                      "rank_c": rank_sites(ids_int, c["ka"] / lengths), "in_hin": sites.in_hin.astype(bool).to_numpy()}
                     ).sort_values("rank_d").to_csv(tmp / "ranking_nseb_backtest2022.csv", index=False)
        figure(tmp / "capture_vs_share_nseb.png", bt, sites, preds, snapshot["test_crashes"], cfg)
        total = time.monotonic() - started
        facts = ["", "### Run facts (Method D)", "",
                 f"- Run ID {args.run_id}; wall-clock {total:.0f} s; D ranking hash `{r_hash}`; independent refit reproduced it: {refit_ok}",
                 f"- A, B, C capture and CIs reproduce v1.1 `backtest.json` exactly (checked in the run).",
                 f"- Leakage gate refused all {len(seeded)} seeded post-cutoff records; each fold re-checks crash dates against its cutoff.", ""]
        v11 = (Path(args.reference_run) / "model_card.md").read_text()
        (tmp / "model_card.md").write_text(build_card(v11, args.run_id, sel, ro, bt, cont, nc["alphas"], nc["hs"], info, facts, diag))
        write_json(tmp / "config.json", cfg)
        manifest = {"schema_version": 1, "run_id": args.run_id, "created": datetime.now(timezone.utc).isoformat(),
                    **git_commit(Path(__file__).resolve().parent), "subsystem": "S2",
                    "extends": Path(args.reference_run).name, "method_d_label": D_LABEL,
                    "selected": {"alpha": sel["alpha"], "h": sel["h"]}, "ranking_hash_d": r_hash,
                    "independent_refit_reproduced": refit_ok, "config_hash": json_hash(cfg),
                    "duration_seconds": round(total, 1), "latest_pointer_changed": False,
                    "files": {str(p.relative_to(tmp)): file_hash(p) for p in sorted(tmp.rglob("*")) if p.is_file()}}
        write_json(tmp / "manifest.json", manifest)
        tmp.rename(out)
        prim = {t: {k: bt["targets"][t][i]["differences"][k] for k in ("D-A", "D-C", "D-B")}
                for t in ("KA",) for i, s in enumerate(bt["targets"][t]) if s["scenario"] == "11pct" and s["length_basis"] == "icd_250ft"}
        log("run_complete", path=str(out), seconds=round(total, 1), selected=sel, ranking_hash=r_hash, refit_ok=refit_ok, ka11=prim)
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(json.dumps({"event": "run_failed", "error_type": type(exc).__name__, "error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
