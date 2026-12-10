"""Predictive citation model: trained only on observed citations, used only when it validates.

Rows are (page, prompt run) pairs: the page's readiness and its citation readiness for that prompt at the
time of the run, the engine, and whether the run cited the page. The model is a regularised logistic
regression (pure Python, deterministic) with Platt calibration.

Order of the data matters: rows are split by time (oldest 60% train, next 20% calibrate, newest 20% test),
so the reported quality is how well the past predicted the future, not how well the model memorised.

Gates:

* Sufficiency (``REQUIREMENTS``): enough rows, cited and not-cited examples, prompts and weeks. Below these
  nothing is trained and the reason says which requirement is short.
* Validation (``ACCEPTANCE``): on the newest rows the model must rank better than chance by a margin
  (AUC), beat the base rate (Brier skill) and be calibrated (expected calibration error). A model that fails is
  kept for inspection with ``status = not_reliable`` and gives no predictions.

Predictions are made only for engines the model was trained on, and carry the observed rate of the matching
calibration bin in the test period beside the estimate.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

MODEL_VERSION = "citation-lr-1.0"
REQUIREMENTS = {"rows": 200, "cited": 30, "not_cited": 30, "prompts": 20, "weeks": 3, "test_cited": 5, "test_not_cited": 5}
ACCEPTANCE = {"auc": 0.65, "brier_skill": 0.05, "ece": 0.10}
DIMS = ("crawlability", "parseability", "structured_data", "token_efficiency", "trust", "quotability")
FACTOR_KEYS = ("direct_answerability", "question_alignment", "relevance", "entity_coverage", "topical_completeness")
PAGE_TYPES = ("home", "article", "product", "service", "docs", "comparison", "pricing", "other")
L2 = 1.0
ITERATIONS = 600
LR = 0.2


def feature_names(engines: Sequence[str]) -> List[str]:
    return ([f"readiness.{d}" for d in DIMS] + ["citation.score"] + [f"citation.{k}" for k in FACTOR_KEYS]
            + [f"page_type.{t}" for t in PAGE_TYPES] + [f"engine.{e}" for e in engines])


def row_features(row: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """Raw (unscaled) features of one dataset row; None when the input was not measured."""
    f: Dict[str, Optional[float]] = {}
    for d in DIMS:
        f[f"readiness.{d}"] = (row.get("readiness") or {}).get(d)
    f["citation.score"] = row.get("citation_score")
    for k in FACTOR_KEYS:
        f[f"citation.{k}"] = (row.get("factors") or {}).get(k)
    pt = row.get("page_type") if row.get("page_type") in PAGE_TYPES else "other"
    for t in PAGE_TYPES:
        f[f"page_type.{t}"] = 1.0 if t == pt else 0.0
    return f


def vectorise(rows: Sequence[Dict[str, Any]], names: List[str], engines: Sequence[str],
              means: Optional[Dict[str, float]] = None, sds: Optional[Dict[str, float]] = None
              ) -> Tuple[List[List[float]], Dict[str, float], Dict[str, float]]:
    raw = []
    for r in rows:
        f = row_features(r)
        for e in engines:
            f[f"engine.{e}"] = 1.0 if r.get("engine") == e else 0.0
        raw.append(f)
    if means is None or sds is None:
        means, sds = {}, {}
        for n in names:
            vals = [x[n] for x in raw if x.get(n) is not None]
            m = sum(vals) / len(vals) if vals else 0.0
            v = sum((y - m) ** 2 for y in vals) / len(vals) if vals else 0.0
            means[n], sds[n] = m, math.sqrt(v) or 1.0
    X = [[((x.get(n) if x.get(n) is not None else means[n]) - means[n]) / sds[n] for n in names] for x in raw]
    return X, means, sds


def _sig(z: float) -> float:
    if z >= 0:
        return 1 / (1 + math.exp(-z))
    e = math.exp(z)
    return e / (1 + e)


def fit_logistic(X: List[List[float]], y: List[int], l2: float = L2, iters: int = ITERATIONS, lr: float = LR
                 ) -> Tuple[List[float], float]:
    """Full-batch gradient descent from zeros: deterministic for the same data."""
    n, k = len(X), len(X[0]) if X else 0
    w, b = [0.0] * k, 0.0
    for _ in range(iters):
        gw, gb = [0.0] * k, 0.0
        for xi, yi in zip(X, y):
            err = _sig(b + sum(wj * xj for wj, xj in zip(w, xi))) - yi
            gb += err
            for j in range(k):
                gw[j] += err * xi[j]
        b -= lr * gb / n
        w = [wj - lr * (gj / n + l2 * wj / n) for wj, gj in zip(w, gw)]
    return w, b


def logit(w: List[float], b: float, x: List[float]) -> float:
    return b + sum(wj * xj for wj, xj in zip(w, x))


def fit_platt(z: List[float], y: List[int]) -> Tuple[float, float]:
    """Calibration map p = sigmoid(a·z + c), fitted on held-out logits with Platt's smoothed targets."""
    pos, neg = sum(y), len(y) - sum(y)
    t = [(pos + 1) / (pos + 2) if yi else 1 / (neg + 2) for yi in y]
    a, c = 1.0, 0.0
    for _ in range(800):
        ga = gc = 0.0
        for zi, ti in zip(z, t):
            err = _sig(a * zi + c) - ti
            ga += err * zi
            gc += err
        a -= 0.1 * ga / len(z)
        c -= 0.1 * gc / len(z)
    return a, c


def auc(p: List[float], y: List[int]) -> Optional[float]:
    pos = [pi for pi, yi in zip(p, y) if yi]
    neg = [pi for pi, yi in zip(p, y) if not yi]
    if not pos or not neg:
        return None
    ranked = sorted(p)
    rank: Dict[float, float] = {}
    i = 0
    while i < len(ranked):
        j = i
        while j + 1 < len(ranked) and ranked[j + 1] == ranked[i]:
            j += 1
        rank[ranked[i]] = (i + j) / 2 + 1
        i = j + 1
    r_pos = sum(rank[x] for x in pos)
    return (r_pos - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def brier(p: List[float], y: List[int]) -> float:
    return sum((pi - yi) ** 2 for pi, yi in zip(p, y)) / len(y)


def log_loss(p: List[float], y: List[int]) -> float:
    eps = 1e-9
    return -sum(yi * math.log(max(eps, pi)) + (1 - yi) * math.log(max(eps, 1 - pi)) for pi, yi in zip(p, y)) / len(y)


def reliability(p: List[float], y: List[int], bins: int = 10) -> Tuple[List[Dict[str, Any]], float]:
    out, ece = [], 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, pi in enumerate(p) if lo <= pi < hi or (b == bins - 1 and pi == 1.0)]
        if not idx:
            continue
        mp = sum(p[i] for i in idx) / len(idx)
        obs = sum(y[i] for i in idx) / len(idx)
        out.append({"from": lo, "to": hi, "count": len(idx), "mean_predicted": round(mp, 4), "observed_rate": round(obs, 4)})
        ece += len(idx) / len(p) * abs(mp - obs)
    return out, ece


def sufficiency(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    cited = sum(1 for r in rows if r["label"])
    have = {"rows": len(rows), "cited": cited, "not_cited": len(rows) - cited,
            "prompts": len({r["prompt_key"] for r in rows}), "weeks": len({r["week"] for r in rows})}
    rows_sorted = sorted(rows, key=lambda r: (r["observed_at"], r["row_id"]))
    test = rows_sorted[int(len(rows_sorted) * 0.8):]
    have["test_cited"] = sum(1 for r in test if r["label"])
    have["test_not_cited"] = len(test) - have["test_cited"]
    short = {k: {"have": have[k], "need": v} for k, v in REQUIREMENTS.items() if have[k] < v}
    return {"have": have, "need": REQUIREMENTS, "short": short, "sufficient": not short}


def coverage(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    def tally(key: str) -> List[Dict[str, Any]]:
        c, pos = Counter(), Counter()
        for r in rows:
            c[r.get(key) or "unknown"] += 1
            pos[r.get(key) or "unknown"] += r["label"]
        return [{"value": k, "rows": n, "cited": pos[k], "cited_rate": round(pos[k] / n, 4)} for k, n in c.most_common()]

    return {"engine": tally("engine"), "topic": tally("topic"), "market": tally("market"), "week": sorted(tally("week"), key=lambda x: x["value"]),
            "page_owner": tally("owner"),
            "from": min((r["observed_at"] for r in rows), default=None), "to": max((r["observed_at"] for r in rows), default=None)}


def train(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Train, calibrate and test. Returns a model record; ``status`` tells whether it may be used."""
    suff = sufficiency(rows)
    cov = coverage(rows)
    digest = hashlib.sha256(json.dumps(sorted(r["row_id"] + str(r["label"]) for r in rows)).encode()).hexdigest()
    base = {"model_version": MODEL_VERSION, "requirements": REQUIREMENTS, "acceptance": ACCEPTANCE, "sufficiency": suff,
            "coverage": cov, "dataset_sha256": digest, "rows": len(rows)}
    if not suff["sufficient"]:
        return {**base, "status": "insufficient_data",
                "reason": "Not enough observed data to train a model that could be validated: "
                          + "; ".join(f"{k.replace('_', ' ')} {v['have']} of {v['need']}" for k, v in suff["short"].items()) + "."}
    rs = sorted(rows, key=lambda r: (r["observed_at"], r["row_id"]))
    n = len(rs)
    tr, ca, te = rs[: int(n * 0.6)], rs[int(n * 0.6): int(n * 0.8)], rs[int(n * 0.8):]
    engines = sorted({r["engine"] for r in tr})
    names = feature_names(engines)
    Xtr, means, sds = vectorise(tr, names, engines)
    ytr = [r["label"] for r in tr]
    w, b = fit_logistic(Xtr, ytr)
    Xca, _, _ = vectorise(ca, names, engines, means, sds)
    yca = [r["label"] for r in ca]
    if 0 < sum(yca) < len(yca):
        a, c = fit_platt([logit(w, b, x) for x in Xca], yca)
    else:
        a, c = 1.0, 0.0
    Xte, _, _ = vectorise(te, names, engines, means, sds)
    yte = [r["label"] for r in te]
    pte = [_sig(a * logit(w, b, x) + c) for x in Xte]
    base_rate = sum(ytr) / len(ytr)
    br = brier(pte, yte)
    br0 = brier([base_rate] * len(yte), yte)
    rel, ece = reliability(pte, yte)
    a_uc = auc(pte, yte)
    skill = 1 - br / br0 if br0 > 0 else 0.0
    metrics = {"auc": None if a_uc is None else round(a_uc, 4), "brier": round(br, 5), "brier_base_rate": round(br0, 5),
               "brier_skill": round(skill, 4), "log_loss": round(log_loss(pte, yte), 5), "ece": round(ece, 4),
               "train_rows": len(tr), "calibration_rows": len(ca), "test_rows": len(te), "train_base_rate": round(base_rate, 4),
               "test_cited_rate": round(sum(yte) / len(yte), 4),
               "split": {"train_to": tr[-1]["observed_at"], "calibration_to": ca[-1]["observed_at"] if ca else None,
                         "test_from": te[0]["observed_at"] if te else None}}
    fails = []
    if a_uc is None or a_uc < ACCEPTANCE["auc"]:
        fails.append(f"ranking quality (AUC) {metrics['auc']} is below {ACCEPTANCE['auc']}")
    if skill < ACCEPTANCE["brier_skill"]:
        fails.append(f"it beats the base rate by {skill:.1%}, less than {ACCEPTANCE['brier_skill']:.0%}")
    if ece > ACCEPTANCE["ece"]:
        fails.append(f"calibration error {ece:.3f} is above {ACCEPTANCE['ece']}")
    weights = sorted(({"feature": nm, "weight": round(wj, 4)} for nm, wj in zip(names, w)), key=lambda x: -abs(x["weight"]))
    return {**base, "status": "validated" if not fails else "not_reliable",
            "reason": "Passed validation on the newest observations." if not fails else "Trained, but not used: " + "; ".join(fails) + ".",
            "metrics": metrics, "reliability": rel, "engines": engines, "features": names, "means": means, "sds": sds,
            "weights": w, "bias": b, "platt": [a, c], "top_weights": weights[:12]}


def predict(model: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
    """A calibrated likelihood for one (page, prompt, engine), or the reason none is given."""
    if model.get("status") != "validated":
        return {"available": False, "reason": model.get("reason") or "No validated model."}
    if row.get("engine") not in model["engines"]:
        return {"available": False, "reason": f"The model was not trained on {row.get('engine')}."}
    X, _, _ = vectorise([row], model["features"], model["engines"], model["means"], model["sds"])
    a, c = model["platt"]
    p = _sig(a * logit(model["weights"], model["bias"], X[0]) + c)
    bin_ = next((b for b in model.get("reliability") or [] if b["from"] <= p < b["to"] or (p == 1.0 and b["to"] == 1.0)), None)
    return {"available": True, "likelihood": round(p, 4), "engine": row.get("engine"),
            "calibration_bin": bin_, "model_id": model.get("model_id"),
            "meaning": "Estimated chance that this page is cited in one run of a prompt like this on this engine, from "
                       f"{model['rows']} observed page-run pairs. An estimate, not a guarantee."}
