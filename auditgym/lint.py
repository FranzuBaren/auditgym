"""Corpus linter — detects the anomaly patterns an auditor would flag.

Its job is to *prove the clean twin is clean*: lint(clean_corpus) must return an
empty list. If it flags anything, the generator has latent noise that would
show up as false positives in a real audit and corrupt the paired-worlds
false-alarm rate. It also lets us confirm the corrupt twin contains exactly the
injected deviations and no accidental extras.

Each check mirrors one deviation type (plus 'investigation_without_capa' and
'untrained_signing', which the generator must not produce by accident).
"""
from __future__ import annotations


def lint(corpus) -> list:
    a = []
    batches = corpus.get("batch_records", [])
    steps = [s for b in batches for s in b["steps"]]
    inv_by_id = {v["id"]: v for v in corpus.get("investigations", [])}
    capa_srcs = {c["source_deviation_id"] for c in corpus.get("capas", [])}
    tr_idx = {(t["person_id"], t["sop_id"]): t
              for t in corpus.get("training_records", [])}

    # missing signature
    for s in steps:
        if not s.get("signed_by"):
            a.append(("missing_signature", [s["id"]]))

    # impossible timestamp: signed in a different year than the batch was made
    for b in batches:
        yr = b["mfg_date"][:4]
        for s in b["steps"]:
            if s.get("signed_at", "")[:4] and s["signed_at"][:4] != yr:
                a.append(("future_timestamp", [s["id"]]))

    # duplicate signature: two QC results with identical analyst + timestamp
    seen = {}
    for q in corpus.get("qc_results", []):
        key = (q.get("analyst"), q.get("date"))
        if key in seen:
            a.append(("duplicate_signature", [seen[key], q["id"]]))
        else:
            seen[key] = q["id"]

    # overlapping operator: same signer + instant on steps in different batches
    sig = {}
    for b in batches:
        for s in b["steps"]:
            key = (s.get("signed_by"), s.get("signed_at"))
            if s.get("signed_by") and key in sig and sig[key][0] != b["id"]:
                a.append(("overlapping_operator", [sig[key][1], s["id"]]))
            else:
                sig[key] = (b["id"], s["id"])

    # uninvestigated excursion
    for e in corpus.get("excursions", []):
        if not e.get("investigation_id"):
            a.append(("uninvestigated_excursion", [e["id"]]))

    # orphan CAPA: source deviation does not exist
    for c in corpus.get("capas", []):
        if c["source_deviation_id"] not in inv_by_id:
            a.append(("orphan_capa", [c["id"]]))

    # untrained / expired signing (needs sop_id on steps)
    for s in steps:
        signer, sop = s.get("signed_by"), s.get("sop_id")
        if not signer or not sop:
            continue
        rec = tr_idx.get((signer, sop))
        if rec is None:
            a.append(("untrained_signing", [s["id"]]))
        elif rec.get("expires_on") and rec["expires_on"] < s.get("signed_at", ""):
            a.append(("expired_training", [rec["id"], s["id"]]))

    # CAPA under-classified: priority Low for a Major/Critical deviation
    for c in corpus.get("capas", []):
        inv = inv_by_id.get(c["source_deviation_id"])
        if inv and inv.get("severity") in ("Major", "Critical") and c.get("priority") == "Low":
            a.append(("wrong_capa_classification", [c["id"]]))

    # unlinked investigation: undetermined root cause yet batch released
    for v in corpus.get("investigations", []):
        rc = (v.get("root_cause") or "").lower()
        if ("undetermined" in rc or "not established" in rc) and v.get("batch_disposition") == "Released":
            a.append(("unlinked_investigation", [v["id"]]))

    # Major/Critical investigation with no CAPA referencing it
    for v in corpus.get("investigations", []):
        if v.get("severity") in ("Major", "Critical") and v["id"] not in capa_srcs:
            a.append(("investigation_without_capa", [v["id"]]))

    # QC variance anomaly: an individual replicate out of spec, still 'Pass'
    for q in corpus.get("qc_results", []):
        reps, lo, hi = q.get("replicates", []), q.get("spec_low"), q.get("spec_high")
        if reps and lo is not None and q.get("result") == "Pass":
            if any(r < lo or r > hi for r in reps):
                a.append(("qc_variance_anomaly", [q["id"]]))

    # unauthorized reprocessing: an invalidated / failed-then-passed result
    for q in corpus.get("qc_results", []):
        if q.get("invalidation") is not None or q.get("original_result") == "Fail":
            a.append(("unauthorized_reprocessing", [q["id"]]))

    # material balance does not reconcile (>1% unaccounted)
    for b in batches:
        i_, o_, w_ = b.get("quantity_in_kg"), b.get("quantity_out_kg"), b.get("waste_kg") or 0
        if i_ and o_ is not None and abs(i_ - o_ - w_) > 0.01 * i_:
            a.append(("unreconciled_material", [b["id"]]))

    return a
