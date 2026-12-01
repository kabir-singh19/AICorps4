# Model card: s2-citywide-v1.2.1-nseb

This run extends v1.1 with post-hoc Method D (NS-EB). Methods A, B, C and the primary config are unchanged; the A/B/C rows below are the v1.1 results, reproduced bit-for-bit in this run.

S2 crash-risk ranking for College Station (S1 network v1_2022, 5,590 segments and 1,634 intersections).

## Methods (fixed in the config before the backtest)

- A: published MPO CSAP high-injury network (Fig. 3.9, digitized), membership from S1 `s2_hin_site`.
- B: NB2 safety performance function on KABC crashes with HSM empirical Bayes, times P(KA|KABC).
- C (primary, EVP 4.2): ML-EB. Poisson LightGBM on site features (no own crash history) for all crashes, EB blend with the site's last 5 years, times P(KABC|crash) and P(KA|KABC) (binomial GLMs shrunk toward the site's own history with 10 pseudo-crashes).
- Stack, LightGBM, LGB-Tot, Naive: the Nov 4 notebook models, reported for comparison only.

## Data and as-of dates

- Backtest: label years 2019-2022, crash history 2016-2022, features TxDOT inventory 2019 (available 2021-08-06), OSM and network as of 2022-12-31. Test: 2023-2025 crashes. The leakage gate refused every seeded post-cutoff record.
- Forecast 2026: refit on label years 2019-2025 with crash history through 2025-12-31; static features unchanged (no newer TxDOT snapshot is in S1).
- Ranking metric: expected K+A crashes per mile per year (`fsi_rate`); intersections use the 250 ft influence length (0.0473 mi) for both rate and flagging (ICD Table 9).

## Backtest (frozen 2022, 1,000 paired crash-level bootstrap resamples)

| Target | Budget | A | B | C | Stack | B-A | C-A | Stack-A |
|---|---|---|---|---|---|---|---|---|
| KA | 5pct (icd_250ft) | 0.795 [0.731, 0.854] | 0.591 [0.520, 0.661] | 0.585 [0.509, 0.661] | 0.585 [0.509, 0.655] | -0.205 [-0.269, -0.140] | -0.211 [-0.275, -0.146] | -0.211 [-0.275, -0.146] |
| KA | 11pct (icd_250ft) | 0.795 [0.731, 0.854] | 0.708 [0.632, 0.772] | 0.696 [0.626, 0.760] | 0.708 [0.637, 0.772] | -0.088 [-0.146, -0.029] | -0.099 [-0.152, -0.047] | -0.088 [-0.140, -0.035] |
| KA | 20pct (icd_250ft) | 0.795 [0.731, 0.854] | 0.778 [0.719, 0.836] | 0.784 [0.719, 0.842] | 0.784 [0.719, 0.842] | -0.018 [-0.070, +0.035] | -0.012 [-0.058, +0.035] | -0.012 [-0.058, +0.035] |
| KA | hin_share (icd_250ft) | 0.795 [0.731, 0.854] | 0.795 [0.731, 0.854] | 0.807 [0.749, 0.860] | 0.813 [0.754, 0.871] | +0.000 [-0.041, +0.053] | +0.012 [-0.029, +0.058] | +0.018 [-0.023, +0.064] |
| KA | hin_matched_counts (icd_250ft) | 0.795 [0.731, 0.854] | 0.784 [0.719, 0.842] | 0.801 [0.737, 0.854] | 0.807 [0.743, 0.860] | -0.012 [-0.053, +0.035] | +0.006 [-0.035, +0.053] | +0.012 [-0.029, +0.058] |
| KA | 11pct (s1_zero_length) | 0.795 [0.731, 0.854] | 0.743 [0.673, 0.807] | 0.754 [0.690, 0.819] | 0.749 [0.678, 0.807] | -0.053 [-0.111, +0.000] | -0.041 [-0.094, +0.012] | -0.047 [-0.099, +0.000] |
| KABC | 5pct (icd_250ft) | 0.794 [0.777, 0.812] | 0.658 [0.638, 0.679] | 0.668 [0.647, 0.691] | 0.667 [0.646, 0.691] | -0.136 [-0.153, -0.120] | -0.126 [-0.142, -0.110] | -0.126 [-0.142, -0.111] |
| KABC | 11pct (icd_250ft) | 0.794 [0.777, 0.812] | 0.755 [0.738, 0.775] | 0.774 [0.758, 0.793] | 0.776 [0.760, 0.795] | -0.038 [-0.052, -0.025] | -0.019 [-0.033, -0.007] | -0.017 [-0.031, -0.005] |
| KABC | 20pct (icd_250ft) | 0.794 [0.777, 0.812] | 0.818 [0.801, 0.836] | 0.830 [0.814, 0.847] | 0.829 [0.813, 0.846] | +0.024 [+0.011, +0.037] | +0.036 [+0.023, +0.048] | +0.035 [+0.023, +0.047] |
| KABC | hin_share (icd_250ft) | 0.794 [0.777, 0.812] | 0.837 [0.821, 0.855] | 0.847 [0.831, 0.862] | 0.844 [0.829, 0.860] | +0.044 [+0.031, +0.055] | +0.053 [+0.040, +0.065] | +0.050 [+0.038, +0.061] |
| KABC | hin_matched_counts (icd_250ft) | 0.794 [0.777, 0.812] | 0.818 [0.802, 0.834] | 0.828 [0.812, 0.845] | 0.831 [0.815, 0.847] | +0.024 [+0.013, +0.036] | +0.034 [+0.023, +0.047] | +0.038 [+0.026, +0.050] |
| KABC | 11pct (s1_zero_length) | 0.794 [0.777, 0.812] | 0.800 [0.784, 0.818] | 0.802 [0.785, 0.819] | 0.806 [0.790, 0.825] | +0.007 [-0.006, +0.019] | +0.008 [-0.005, +0.021] | +0.013 [+0.000, +0.025] |

Primary (KA, 11%): C flagged 0.1099 of network length, B 0.1100; test K+A crashes in the area 171.

**Equal-length comparison.** The FSR-required primary result stays the 11% row. The HIN covers 0.2483 of network length, so the fairest like-for-like row gives B, C and D the same length (`hin_share`). At that length, K+A: A 0.795, B 0.795 (B-A +0.000 [-0.041, +0.053]), C 0.807 (C-A +0.012 [-0.029, +0.058]), D 0.795 (D-A +0.000 [-0.041, +0.047]); K+A+B+C: A 0.794, B 0.837 (B-A +0.044 [+0.031, +0.055]), C 0.847 (C-A +0.053 [+0.040, +0.065]), D 0.836 (D-A +0.043 [+0.031, +0.054]). Intervals are 95% paired bootstrap CIs. Results that favour the HIN stay in the tables above and below.


## Method D (NS-EB)

**post-hoc extension, hyperparameters selected on pre-2023 rolling origin; not the FSR primary method.**

Network-Smoothed Empirical Bayes borrows strength from neighbouring sites on the road graph. Let N_i be method C's annual EB count for all crashes (the EB blend, before the severity shares) and d_ij the centre-to-centre distance in meters (EPSG:32614) between sites i and j that are within 250 m (`neighbor_pairs_250m`). Then

    w_ij = exp(-d_ij / h) / sum_k exp(-d_ik / h)        (row-normalized, no self loops)
    N~_i = alpha * N_i + (1 - alpha) * sum_j w_ij * N_j
    fsi_rate_i = N~_i * P(KABC|crash)_i * P(KA|KABC)_i / length_i

Smoothing is on expected crash counts; C's own severity shares and the same lengths (intersections 0.0473 mi) turn the result into K+A per mile per year. alpha = 1 returns C exactly.

- Graph: 6656 sites, 64706 undirected pairs within 250 m, stored as scipy CSR. 3 sites have no neighbor within 250 m and keep N~ = N. Intersections have no special link rule: they connect to every site (segment or intersection) whose centre is within 250 m, which includes their approach segments; no road topology is used. Smoothing therefore mixes counts of 0.1 mi segments with counts of intersections.
- With a 250 m cutoff, h = 500 m weights are nearly uniform over the neighbors (exp(-d/500) is 0.6 to 1 for d <= 250 m); h = 100 m favours the closest neighbors.
- Grid: alpha in [0.5, 0.6, 0.7, 0.8, 0.9], h in [100, 250, 500] m. Selection rule: best mean K+A capture at 11% of length over the three rolling-origin folds below (ties: larger alpha, then smaller h). No 2023-2025 data was used to choose.
- **Selected: alpha = 0.7, h = 250 m** (mean fold capture 0.831; C on the same folds 0.871).

**Verdict on D (D does not beat C and does not beat A at the FSR primary budget).** At 11% on K+A, D captures 0.678 vs C 0.696 and A 0.795 (D-C -0.018 [-0.053, +0.012], D-A -0.117 [-0.175, -0.064]). At the HIN's equal length D captures 0.795 (D-C -0.012 [-0.035, +0.012], D-A +0.000 [-0.041, +0.047]). Across the 10 target x budget rows, D-C is better in 0, worse in 5, not significant in 5; D-A is better in 3, worse in 4, not significant in 3. On the rolling-origin folds C averaged 0.871 and the selected D 0.831. Contiguity at 11%: D 86 corridors, C 113, B 149, HIN 12.

### Rolling-origin selection (pre-2023 only)

Fold k: C is refitted with label years ending at the cutoff and crash history through the cutoff, then scored on the next year's matched K+A crashes. The leakage gate (no crash row dated after the cutoff) runs in every fold.

| Fold | Fit through | Label years | Test year | Test K+A crashes (matched) | C capture |
|---|---|---|---|---|---|
| 1 | 2019-12-31 | 2018-2019 | 2020 | 30 | 0.800 |
| 2 | 2020-12-31 | 2019-2020 | 2021 | 36 | 0.889 |
| 3 | 2021-12-31 | 2019-2021 | 2022 | 52 | 0.923 |

| alpha | h (m) | Fold 1 | Fold 2 | Fold 3 | Mean |
|---|---|---|---|---|---|
| 0.5 | 100 | 0.633 | 0.833 | 0.846 | 0.771 |
| 0.5 | 250 | 0.633 | 0.861 | 0.865 | 0.787 |
| 0.5 | 500 | 0.633 | 0.861 | 0.865 | 0.787 |
| 0.6 | 100 | 0.633 | 0.833 | 0.904 | 0.790 |
| 0.6 | 250 | 0.667 | 0.861 | 0.885 | 0.804 |
| 0.6 | 500 | 0.667 | 0.861 | 0.885 | 0.804 |
| 0.7 | 100 | 0.700 | 0.861 | 0.904 | 0.822 |
| 0.7 | 250 | 0.700 | 0.889 | 0.904 | 0.831 **(selected)** |
| 0.7 | 500 | 0.700 | 0.889 | 0.904 | 0.831 |
| 0.8 | 100 | 0.700 | 0.861 | 0.904 | 0.822 |
| 0.8 | 250 | 0.700 | 0.861 | 0.904 | 0.822 |
| 0.8 | 500 | 0.700 | 0.861 | 0.904 | 0.822 |
| 0.9 | 100 | 0.700 | 0.861 | 0.923 | 0.828 |
| 0.9 | 250 | 0.700 | 0.861 | 0.923 | 0.828 |
| 0.9 | 500 | 0.700 | 0.861 | 0.923 | 0.828 |

Fold caveats: (1) fold 1 uses label years 2018-2019 (not 2019 alone) because C needs two label years (one held out for k and early stopping); (2) the static features are single vintages (TxDOT inventory 2019, available 2021-08-06; OSM and network 2022-12-31) because S1 holds no earlier vintage, so the static-feature part of the leakage gate cannot be satisfied for the 2019-2021 cutoffs; only crash history and labels are cut at each fold's date; (3) fold crashes are the matched crashes in the analysis area, so the denominator is matched K+A crashes only (the same for every grid point); (4) one fold has only a few dozen K+A crashes, so the selection is noisy.

### Final backtest on 2023-2025 (D frozen at the selected values, run once)

1,000 paired crash-level bootstrap resamples, seed 42. Capture with 95% CI; differences are paired.

| Target | Budget | A | B | C | D | D-A | D-C | D-B |
|---|---|---|---|---|---|---|---|---|
| KA | 5pct | 0.795 [0.731, 0.854] | 0.591 [0.520, 0.661] | 0.585 [0.509, 0.661] | 0.561 [0.485, 0.637] | -0.234 [-0.298, -0.170] | -0.023 [-0.058, +0.006] | -0.029 [-0.070, +0.012] |
| KA | 11pct | 0.795 [0.731, 0.854] | 0.708 [0.632, 0.772] | 0.696 [0.626, 0.760] | 0.678 [0.614, 0.749] | -0.117 [-0.175, -0.064] | -0.018 [-0.053, +0.012] | -0.029 [-0.076, +0.012] |
| KA | 20pct | 0.795 [0.731, 0.854] | 0.778 [0.719, 0.836] | 0.784 [0.719, 0.842] | 0.754 [0.690, 0.819] | -0.041 [-0.082, +0.000] | -0.029 [-0.058, -0.006] | -0.023 [-0.064, +0.012] |
| KA | hin_share | 0.795 [0.731, 0.854] | 0.795 [0.731, 0.854] | 0.807 [0.749, 0.860] | 0.795 [0.731, 0.854] | +0.000 [-0.041, +0.047] | -0.012 [-0.035, +0.012] | +0.000 [-0.029, +0.029] |
| KA | hin_matched_counts | 0.795 [0.731, 0.854] | 0.784 [0.719, 0.842] | 0.801 [0.737, 0.854] | 0.784 [0.719, 0.842] | -0.012 [-0.053, +0.029] | -0.018 [-0.041, +0.000] | +0.000 [-0.029, +0.029] |
| KABC | 5pct | 0.794 [0.777, 0.812] | 0.658 [0.638, 0.679] | 0.668 [0.647, 0.691] | 0.638 [0.617, 0.659] | -0.156 [-0.172, -0.139] | -0.030 [-0.041, -0.019] | -0.020 [-0.031, -0.008] |
| KABC | 11pct | 0.794 [0.777, 0.812] | 0.755 [0.738, 0.775] | 0.774 [0.758, 0.793] | 0.757 [0.739, 0.776] | -0.037 [-0.051, -0.023] | -0.017 [-0.026, -0.009] | +0.001 [-0.008, +0.013] |
| KABC | 20pct | 0.794 [0.777, 0.812] | 0.818 [0.801, 0.836] | 0.830 [0.814, 0.847] | 0.816 [0.800, 0.834] | +0.023 [+0.011, +0.035] | -0.013 [-0.020, -0.006] | -0.001 [-0.010, +0.006] |
| KABC | hin_share | 0.794 [0.777, 0.812] | 0.837 [0.821, 0.855] | 0.847 [0.831, 0.862] | 0.836 [0.821, 0.853] | +0.043 [+0.031, +0.054] | -0.011 [-0.016, -0.004] | -0.001 [-0.008, +0.006] |
| KABC | hin_matched_counts | 0.794 [0.777, 0.812] | 0.818 [0.802, 0.834] | 0.828 [0.812, 0.845] | 0.825 [0.809, 0.841] | +0.031 [+0.019, +0.043] | -0.003 [-0.009, +0.002] | +0.007 [+0.000, +0.014] |

Flagged length share of D, 11% budget: KA 0.1100, KABC 0.1100.

### Contiguity diagnostic (K+A rankings, icd_250ft lengths)

Flagged sites are joined when their centres are within 250 m; a corridor is a connected component. Caveat: parallel roads within 250 m merge into one corridor, and a skipped site (about 320 m between centres of segments two apart) breaks one.

| Budget | Method | Flagged sites | Corridors | Mean corridor length (mi) | Mean sites per corridor | Singletons | Longest (mi) |
|---|---|---|---|---|---|---|---|
| 11pct | A | 1608 | 12 | 9.514 | 134.00 | 1 | 106.89 |
| 11pct | B | 770 | 149 | 0.339 | 5.17 | 85 | 28.17 |
| 11pct | C | 751 | 113 | 0.447 | 6.65 | 66 | 35.57 |
| 11pct | D | 720 | 86 | 0.588 | 8.37 | 52 | 30.60 |
| hin_share | A | 1608 | 12 | 9.514 | 134.00 | 1 | 106.89 |
| hin_share | B | 1804 | 89 | 1.283 | 20.27 | 44 | 93.31 |
| hin_share | C | 1735 | 75 | 1.522 | 23.13 | 39 | 95.92 |
| hin_share | D | 1669 | 73 | 1.564 | 22.86 | 35 | 101.20 |

![capture vs length share](capture_vs_share_nseb.png)

### Post-hoc spatial diagnostics (not used for selection)

Run after alpha and h were frozen; they describe the result and change none of it.

**Spatial autocorrelation of C's 2023-2025 residuals** (observed minus 3 x annual prediction, W = row-normalized, h = 250 m, 999 permutations). If the premise of D holds, C's residuals should cluster along corridors (I well above 0).

| Residual | Model | Moran's I | Permutation z | p (two-sided) |
|---|---|---|---|---|
| KA | C | +0.0087 | +1.74 | 0.077 |
| KABC | C | +0.0016 | +0.33 | 0.719 |
| KA | D | +0.0065 | +1.31 | 0.162 |
| KABC | D | -0.0332 | -6.64 | 0.001 |

**Spatial block bootstrap vs crash-level bootstrap** (1 km grid cell; each unmatched crash is its own block; 1000 resamples). CI width of the paired difference, and Holm-adjusted p-values across all 30 D comparisons (two-sided bootstrap p).

| Target | Budget | Pair | Diff | iid width | block width | blocks | Holm p (iid) | Holm p (block) |
|---|---|---|---|---|---|---|---|---|
| KA | 11pct | D-A | -0.117 | 0.111 | 0.116 | 76 | 0.060 | 0.060 |
| KA | 11pct | D-C | -0.018 | 0.064 | 0.074 | 76 | 1.000 | 1.000 |
| KA | 11pct | D-B | -0.029 | 0.088 | 0.086 | 76 | 1.000 | 1.000 |
| KA | 20pct | D-A | -0.041 | 0.082 | 0.085 | 76 | 0.985 | 1.000 |
| KA | 20pct | D-C | -0.029 | 0.053 | 0.051 | 76 | 0.396 | 0.336 |
| KA | 20pct | D-B | -0.023 | 0.076 | 0.075 | 76 | 1.000 | 1.000 |
| KA | hin_share | D-A | +0.000 | 0.088 | 0.094 | 76 | 1.000 | 1.000 |
| KA | hin_share | D-C | -0.012 | 0.047 | 0.054 | 76 | 1.000 | 1.000 |
| KA | hin_share | D-B | +0.000 | 0.058 | 0.056 | 76 | 1.000 | 1.000 |
| KABC | 11pct | D-A | -0.037 | 0.028 | 0.054 | 350 | 0.060 | 0.220 |
| KABC | 11pct | D-C | -0.017 | 0.016 | 0.029 | 350 | 0.060 | 0.360 |
| KABC | 11pct | D-B | +0.001 | 0.021 | 0.038 | 350 | 1.000 | 1.000 |
| KABC | 20pct | D-A | +0.023 | 0.024 | 0.042 | 350 | 0.060 | 0.494 |
| KABC | 20pct | D-C | -0.013 | 0.014 | 0.020 | 350 | 0.060 | 0.150 |
| KABC | 20pct | D-B | -0.001 | 0.016 | 0.024 | 350 | 1.000 | 1.000 |
| KABC | hin_share | D-A | +0.043 | 0.024 | 0.044 | 350 | 0.060 | 0.060 |
| KABC | hin_share | D-C | -0.011 | 0.012 | 0.016 | 350 | 0.060 | 0.104 |
| KABC | hin_share | D-B | -0.001 | 0.014 | 0.020 | 350 | 1.000 | 1.000 |

Block intervals are wider than crash-level intervals in 73% of the 30 comparisons. All rows are in `spatial_diagnostics.json`.

**Capture-curve AUC** (mean capture over 1-30% of length; A is a single point and has no curve):

| Target | B | C | D | D-C | D-B | C-B |
|---|---|---|---|---|---|---|
| KA | 0.700 [0.643, 0.756] | 0.709 [0.653, 0.765] | 0.686 [0.630, 0.745] | -0.023 [-0.037, -0.010] | -0.014 [-0.034, +0.004] | +0.009 [-0.004, +0.022] |
| KABC | 0.759 [0.744, 0.775] | 0.768 [0.754, 0.785] | 0.754 [0.739, 0.770] | -0.015 [-0.018, -0.011] | -0.005 [-0.009, -0.000] | +0.010 [+0.007, +0.013] |

**Agreement at 11% (K+A):** Jaccard of flagged sets A-C 0.329, A-D 0.339, C-D 0.675, B-C 0.748; Kendall tau of full rankings C vs D +0.667, B vs C +0.633.


### Run facts (Method D)

- Run ID s2-citywide-v1.2.1-nseb; wall-clock 186 s; D ranking hash `e69e9e1c6b89e14693ab5a77b433e431f7f5a2d2486827e2c49894f606b4369a`; independent refit reproduced it: True
- A, B, C capture and CIs reproduce v1.1 `backtest.json` exactly (checked in the run).
- Leakage gate refused all 5 seeded post-cutoff records; each fold re-checks crash dates against its cutoff.

## Calibration (2023-2025, matched crashes; methods of v1.1)

- SPF+EB: predicted/observed KA 0.74, KABC 1.01
- ML-EB: predicted/observed KA 0.74, KABC 1.01
- Stack: predicted/observed KA 0.90, KABC 1.24
- Severity P(KA|crash): Brier score 0.0358 on 4114 known-severity crashes

## Run facts (v1.1 reference run; BIT, forecast and timings below were NOT re-run in this run)

- Training and scoring time: 753 s (stages in manifest.json)
- Reload of saved models reproduced the ranking: True
- Independent refit reproduced the ranking hash: True
- Ranking hash: `875ded04c67aa6044148e5150a1c6eebfab4070cf3292c83bd7dd6eeb1d369cc`
- BIT: 20/20 seeded faults detected, 0 false alarms in 20 clean refits (PASS)
- Forecast: 746 sites flagged (364 segments, 382 intersections), 0.1100 of network length

## Limits

- One city: 4 label years for the backtest fit. KA counts are small, so KA intervals are wide.
- No pedestrian/bicycle crash field in the delivered CRIS exports; no streetlight layer.
- AADT is missing on OSM-only streets; those take their functional-class median (flag `aadt_imputed`).
- Explanations are TreeSHAP of the ML-EB prior (site features); the EB history blend is reported separately as `eb_weight`, `ka_3y`, `kabc_3y`.
