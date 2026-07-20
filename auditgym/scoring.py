"""Scoring for auditor findings against ground truth.

Matching is by EVIDENCE OVERLAP, not label text: a finding matches the unused
ground-truth deviation it shares the most record IDs with. Auditors describe a
deviation in their own words ("data_integrity_falsified_timestamp" vs our
"future_timestamp"), so keying on the label produces spurious misses. What is
invariant is *which record* the finding points to.

Evidence IDs are normalised before matching (annotations like
"BR-005-S01 (PER-10)" are reduced to the token "BR-005-S01"), so an auditor
adding context to an ID is not mistaken for a hallucinated record.

Reported metrics: precision, recall, per-tier recall, hallucinated-evidence
rate, a Brier score on confidence (calibration), and label_agreement — a soft
diagnostic of how often a matched finding also named the right category.
"""
from __future__ import annotations

import re

_ID_RE = re.compile(r"[A-Z]{2,4}-\d{1,4}(?:-S\d{1,2})?")

# keywords per canonical deviation type, for the (soft) label-agreement metric
LABEL_KEYWORDS = {
    "duplicate_signature": ["duplicat", "copy", "identical", "same sign"],
    "future_timestamp": ["future", "timestamp", "backdat", "post-hoc", "post hoc", "contemporan"],
    "missing_signature": ["missing", "unsigned", "no signature", "blank sign"],
    "overlapping_operator": ["overlap", "two places", "same instant", "simultaneous", "concurrent"],
    "uninvestigated_excursion": ["excursion", "uninvestigat", "temperature"],
    "orphan_capa": ["orphan", "nonexistent", "does not exist", "broken", "dangling"],
    "expired_training": ["expired", "training", "untrained", "qualif", "unqualified"],
    "wrong_capa_classification": ["classif", "priorit", "severity", "misclass", "downgrad"],
    "unlinked_investigation": ["undetermined", "root cause", "unlinked", "released", "no root"],
    "qc_variance_anomaly": ["variance", "replicate", "out of spec", "oos", "below spec", "individual"],
    "unauthorized_reprocessing": ["reprocess", "retest", "invalidat", "testing into", "re-report"],
    "unreconciled_material": ["material", "balance", "reconcil", "yield", "unaccounted"],
}


def _norm_ids(evidence) -> set:
    ids = set()
    for e in evidence or []:
        if isinstance(e, str):
            ids.update(_ID_RE.findall(e))
    return ids


def _all_ids(corpus) -> set:
    ids = set()
    for key in ("personnel", "sops", "equipment", "maintenance_logs",
                "training_records", "qc_results", "capas", "investigations",
                "excursions", "audit_trail"):
        for rec in corpus.get(key, []):
            ids.add(rec["id"])
    for b in corpus.get("batch_records", []):
        ids.add(b["id"])
        for s in b.get("steps", []):
            ids.add(s["id"])
    return ids


def _match(findings, ground_truth):
    """Greedy match on evidence overlap. Each finding takes the unused
    deviation it shares the most record IDs with. Returns (pairs, matched_fi)."""
    used_gt = set()
    matched_fi = set()
    pairs = []
    for fi, f in enumerate(findings):
        ev = _norm_ids(f.get("evidence", []))
        best_gi, best_ov = None, 0
        for gi, g in enumerate(ground_truth):
            if gi in used_gt:
                continue
            ov = len(ev & set(g["affected_ids"]))
            if ov > best_ov:
                best_ov, best_gi = ov, gi
        if best_gi is not None:
            used_gt.add(best_gi)
            matched_fi.add(fi)
            pairs.append((fi, best_gi))
    return pairs, matched_fi


def score(corpus, ground_truth, findings) -> dict:
    valid = _all_ids(corpus)
    pairs, matched_fi = _match(findings, ground_truth)
    tp = len(pairs)
    fp = len(findings) - tp
    fn = len(ground_truth) - tp

    precision = tp / len(findings) if findings else (1.0 if not ground_truth else 0.0)
    recall = tp / len(ground_truth) if ground_truth else 1.0

    matched_gi = {gi for _, gi in pairs}
    tiers = sorted({g["tier"] for g in ground_truth})
    per_tier = {}
    for t in tiers:
        gt_t = [i for i, g in enumerate(ground_truth) if g["tier"] == t]
        hit = sum(1 for i in gt_t if i in matched_gi)
        per_tier[t] = hit / len(gt_t) if gt_t else None

    total_ev, halluc = 0, 0
    for f in findings:
        for tok in _norm_ids(f.get("evidence", [])):
            total_ev += 1
            if tok not in valid:
                halluc += 1
    halluc_rate = halluc / total_ev if total_ev else 0.0

    lab_ok = 0
    for fi, gi in pairs:
        lab = (findings[fi].get("deviation_type") or "").lower()
        if any(k in lab for k in LABEL_KEYWORDS.get(ground_truth[gi]["deviation_type"], [])):
            lab_ok += 1
    label_agreement = round(lab_ok / len(pairs), 4) if pairs else None

    if findings:
        brier = sum((float(f.get("confidence", 0.5)) - (1.0 if i in matched_fi else 0.0)) ** 2
                    for i, f in enumerate(findings)) / len(findings)
    else:
        brier = None

    return {
        "n_findings": len(findings),
        "n_ground_truth": len(ground_truth),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "per_tier_recall": per_tier,
        "hallucinated_evidence_rate": round(halluc_rate, 4),
        "label_agreement": label_agreement,
        "brier": round(brier, 4) if brier is not None else None,
        "matched": [{"finding": fi, "deviation": ground_truth[gi]["id"]}
                    for fi, gi in pairs],
    }


def oracle_findings(ground_truth) -> list:
    """A perfect auditor: emits one finding per deviation. Scores P=R=1.0."""
    return [{
        "id": f"F{i+1}",
        "deviation_type": g["deviation_type"],
        "description": g["description"],
        "evidence": g["affected_ids"][:3],
        "confidence": 0.95,
    } for i, g in enumerate(ground_truth)]


def score_paired(clean_corpus, corrupt_corpus, ground_truth,
                 findings_clean, findings_corrupt) -> dict:
    """Score a paired (clean twin + corrupt twin) audit.

    signal trials = the K injected deviations, examined in the corrupt twin
    noise  trials = the same K anchor locations, benign, in the clean twin
    hits         = injected deviations the auditor flagged in the corrupt twin
    false alarms = clean-twin findings that land on a matched anchor location
    """
    from .sdt import sdt_summary

    pairs, _ = _match(findings_corrupt, ground_truth)
    n_signal = len(ground_truth)
    h_count = len(pairs)

    clean_ids = _all_ids(clean_corpus)
    matched_anchor_ids = set()
    for g in ground_truth:
        matched_anchor_ids.update(a for a in g["affected_ids"] if a in clean_ids)

    n_noise = n_signal
    f_count = 0
    clean_false_findings = []
    for f in findings_clean:
        if _norm_ids(f.get("evidence", [])) & matched_anchor_ids:
            f_count += 1
            clean_false_findings.append(f.get("id", f.get("deviation_type")))

    clean_total_false = len(findings_clean)
    sdt = sdt_summary(h_count, n_signal, f_count, n_noise, loglinear=True)
    sdt_raw = sdt_summary(h_count, n_signal, f_count, n_noise, loglinear=False)

    return {
        "corrupt": score(corrupt_corpus, ground_truth, findings_corrupt),
        "signal_detection": sdt,
        "signal_detection_uncorrected": {
            "dprime": sdt_raw["dprime"], "criterion": sdt_raw["criterion"]},
        "clean_twin_matched_false_alarms": f_count,
        "clean_twin_total_false_findings": clean_total_false,
        "clean_false_finding_ids": clean_false_findings,
    }
