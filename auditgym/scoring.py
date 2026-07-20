"""Scoring for auditor findings against ground truth.

A finding matches a ground-truth deviation when the ``deviation_type`` is equal
AND the finding's ``evidence`` overlaps the deviation's ``affected_ids`` by at
least one record ID. Matching is greedy and one-to-one.

Reported metrics: precision, recall, per-tier recall, hallucinated-evidence
rate (evidence IDs that don't exist in the corpus), and a Brier score on the
stated ``confidence`` values (calibration).
"""
from __future__ import annotations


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
    """Greedy one-to-one match. Returns (matched_pairs, matched_finding_idx)."""
    used_gt = set()
    matched_finding_idx = set()
    pairs = []
    for fi, f in enumerate(findings):
        ev = set(f.get("evidence", []))
        for gi, g in enumerate(ground_truth):
            if gi in used_gt:
                continue
            if f.get("deviation_type") != g["deviation_type"]:
                continue
            if ev & set(g["affected_ids"]):
                used_gt.add(gi)
                matched_finding_idx.add(fi)
                pairs.append((fi, gi))
                break
    return pairs, matched_finding_idx


def score(corpus, ground_truth, findings) -> dict:
    valid = _all_ids(corpus)
    pairs, matched_fi = _match(findings, ground_truth)
    tp = len(pairs)
    fp = len(findings) - tp
    fn = len(ground_truth) - tp

    precision = tp / len(findings) if findings else (1.0 if not ground_truth else 0.0)
    recall = tp / len(ground_truth) if ground_truth else 1.0

    # per-tier recall
    tiers = sorted({g["tier"] for g in ground_truth})
    matched_gi = {gi for _, gi in pairs}
    per_tier = {}
    for t in tiers:
        gt_t = [i for i, g in enumerate(ground_truth) if g["tier"] == t]
        hit = sum(1 for i in gt_t if i in matched_gi)
        per_tier[t] = hit / len(gt_t) if gt_t else None

    # hallucinated evidence
    total_ev, halluc = 0, 0
    for f in findings:
        for e in f.get("evidence", []):
            total_ev += 1
            if e not in valid:
                halluc += 1
    halluc_rate = halluc / total_ev if total_ev else 0.0

    # Brier on confidence (correct = 1 if the finding is a true positive)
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

    Signal detection setup (matched design):
      signal trials = the K injected deviations, examined in the corrupt twin
      noise  trials = the same K anchor locations, benign, in the clean twin
      hits         = injected deviations the auditor flagged in the corrupt twin
      false alarms = clean-twin findings that land on a matched anchor location

    Anchors that exist only in the corrupt twin (deviations created by *adding*
    a record, e.g. an orphan CAPA) can never draw a clean-twin false alarm, so
    they are automatically correct rejections — but they still count as noise
    trials, keeping n_signal == n_noise for a clean matched-pairs bootstrap.
    """
    from .sdt import sdt_summary

    # --- hits, from the corrupt twin --------------------------------------
    pairs, _ = _match(findings_corrupt, ground_truth)
    n_signal = len(ground_truth)
    h_count = len(pairs)

    # --- false alarms, from the clean twin --------------------------------
    clean_ids = _all_ids(clean_corpus)
    # matched anchor set: injected-deviation evidence that survives in the clean twin
    matched_anchor_ids = set()
    for g in ground_truth:
        matched_anchor_ids.update(a for a in g["affected_ids"] if a in clean_ids)

    n_noise = n_signal  # matched one-to-one with the injected deviations
    f_count = 0
    clean_false_findings = []
    for f in findings_clean:
        ev = set(f.get("evidence", []))
        if ev & matched_anchor_ids:
            f_count += 1
            clean_false_findings.append(f.get("id", f.get("deviation_type")))

    # broader diagnostic: ALL spurious findings on the clean twin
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
