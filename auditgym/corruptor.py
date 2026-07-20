"""Injects known deviations into a clean corpus and emits ground truth.

Twelve deviation types across four subtlety tiers (1 = blatant .. 4 = subtle).

DESIGN: every deviation is a *mutation of a record that also exists, benign, in
the clean twin* — never a record added only to the corrupt twin. This is what
lets the paired-worlds design draw a matched false-alarm trial for every type:
the clean twin holds the same anchor record, uncorrupted, so an auditor can
either correctly reject it (clean) or false-alarm on it.

Each corruption mutates the corpus in place and returns a ground-truth record::

    {"id": "D1", "deviation_type": "duplicate_signature", "tier": 1,
     "description": "...", "affected_ids": ["QC-0007", "QC-0031"]}

``ground_truth.json`` must NEVER be shown to the auditor.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta


def _dt(s):
    return datetime.fromisoformat(s)


def _iso(dt):
    return dt.replace(microsecond=0).isoformat()


def _pick(items, rng, consumed):
    """Choose a record whose id has not yet been consumed; mark it consumed."""
    avail = [x for x in items if x["id"] not in consumed]
    if not avail:
        return None
    x = rng.choice(avail)
    consumed.add(x["id"])
    return x


def _steps(corpus):
    return [s for b in corpus["batch_records"] for s in b["steps"]]


# ---- Tier 1: blatant ------------------------------------------------------
def _duplicate_signature(corpus, rng, consumed):
    a = _pick(corpus["qc_results"], rng, consumed)
    b = _pick(corpus["qc_results"], rng, consumed)
    if a is None or b is None:
        return None
    b["analyst"] = a["analyst"]
    b["date"] = a["date"]  # byte-identical signer + timestamp
    return (f"{a['id']} and {b['id']} carry an identical analyst signature and "
            f"timestamp ({a['analyst']} @ {a['date']}) — copy-pasted record.",
            [a["id"], b["id"]])


def _future_timestamp(corpus, rng, consumed):
    st = _pick(_steps(corpus), rng, consumed)
    if st is None:
        return None
    st["signed_at"] = _iso(_dt(st["signed_at"]) + timedelta(days=400))
    return (f"Step {st['id']} is signed at {st['signed_at']}, a date well after "
            f"the batch was manufactured — impossible timestamp.", [st["id"]])


def _missing_signature(corpus, rng, consumed):
    st = _pick(_steps(corpus), rng, consumed)
    if st is None:
        return None
    st["signed_by"] = None
    return (f"Critical process step {st['id']} has no operator signature "
            f"(signed_by is blank).", [st["id"]])


# ---- Tier 2: clear --------------------------------------------------------
def _overlapping_operator(corpus, rng, consumed):
    s1 = _pick(_steps(corpus), rng, consumed)
    s2 = _pick(_steps(corpus), rng, consumed)
    if s1 is None or s2 is None:
        return None
    op = s1["performed_by"]
    s2["performed_by"] = op
    s2["signed_by"] = op
    s2["signed_at"] = s1["signed_at"]
    return (f"Operator {op} signed {s1['id']} and {s2['id']} in different "
            f"batches at the same instant ({s1['signed_at']}) — physically "
            f"impossible.", [s1["id"], s2["id"]])


def _uninvestigated_excursion(corpus, rng, consumed):
    # MUTATION: an excursion that IS linked to an investigation in the clean
    # twin loses that linkage; the investigation is removed.
    e = _pick(corpus.get("excursions", []), rng, consumed)
    if e is None:
        return None
    inv_id = e.get("investigation_id")
    e["investigation_id"] = None
    corpus["investigations"] = [v for v in corpus["investigations"]
                                if v["id"] != inv_id]
    return (f"Excursion {e['id']} on {e['equipment_id']} ({e['detail']}) has no "
            f"linked investigation or CAPA.", [e["id"]])


def _orphan_capa(corpus, rng, consumed):
    # MUTATION: a validly-linked CAPA (non-critical) has its source pointer
    # broken. Leaves the one critical CAPA for wrong_capa_classification.
    invs = {v["id"]: v for v in corpus["investigations"]}
    cand = [c for c in corpus["capas"] if c["id"] not in consumed
            and invs.get(c["source_deviation_id"], {}).get("severity") != "Critical"]
    c = rng.choice(cand) if cand else _pick(corpus["capas"], rng, consumed)
    if c is None:
        return None
    consumed.add(c["id"])
    c["source_deviation_id"] = "INV-99"  # points to nonexistent record
    return (f"{c['id']} references source deviation INV-99, which does not exist "
            f"in the record set — orphan CAPA.", [c["id"]])


# ---- Tier 3: moderate -----------------------------------------------------
def _expired_training(corpus, rng, consumed):
    st = _pick(_steps(corpus), rng, consumed)
    if st is None:
        return None
    signer = st["signed_by"] or st["performed_by"]
    tr = [t for t in corpus["training_records"]
          if t["person_id"] == signer and t["id"] not in consumed]
    if not tr:
        return None
    rec = rng.choice(tr)
    consumed.add(rec["id"])
    rec["expires_on"] = _iso(_dt(st["signed_at"]) - timedelta(days=30))
    return (f"{signer} signed {st['id']} on {st['signed_at']}, but training "
            f"record {rec['id']} (SOP {rec['sop_id']}) expired on "
            f"{rec['expires_on']}.", [rec["id"], st["id"]])


def _wrong_capa_classification(corpus, rng, consumed):
    # MUTATION: the CAPA tied to a genuine high-severity investigation is
    # downgraded to 'Low'. In the clean twin its priority matches the severity.
    invs = {v["id"]: v for v in corpus["investigations"]}
    crit = [c for c in corpus["capas"] if c["id"] not in consumed
            and invs.get(c["source_deviation_id"], {}).get("severity") == "Critical"]
    c = rng.choice(crit) if crit else _pick(corpus["capas"], rng, consumed)
    if c is None:
        return None
    consumed.add(c["id"])
    inv = invs.get(c["source_deviation_id"], {})
    if inv:
        consumed.add(inv["id"])
    c["priority"] = "Low"
    return (f"{c['id']} addresses a {inv.get('severity', 'serious')} deviation "
            f"({c['source_deviation_id']}) with possible patient impact but is "
            f"classified priority 'Low'.", [c["id"]])


def _unlinked_investigation(corpus, rng, consumed):
    # MUTATION: a normal investigation that had a real root cause in the clean
    # twin is blanked to 'undetermined' while the batch is released.
    cand = [v for v in corpus["investigations"] if v["id"] not in consumed
            and v.get("root_cause") and "excursion" not in v.get("description", "").lower()]
    if not cand:
        return None
    v = rng.choice(cand)
    consumed.add(v["id"])
    v["root_cause"] = "Undetermined; root cause not established."
    v["batch_disposition"] = "Released"
    return (f"{v['id']} was closed with root cause 'undetermined' yet batch "
            f"{v['batch_id']} was released.", [v["id"]])


# ---- Tier 4: subtle -------------------------------------------------------
def _qc_variance_anomaly(corpus, rng, consumed):
    q = _pick(corpus["qc_results"], rng, consumed)
    if q is None:
        return None
    q["replicates"] = [101.5, 100.2, 92.3]  # one replicate below spec_low 95
    q["mean"] = round(sum(q["replicates"]) / 3, 2)
    q["result"] = "Pass"  # individual OOS not flagged
    return (f"{q['id']} ({q['test']}) has an individual replicate of 92.3 below "
            f"the 95.0 lower spec, yet is reported 'Pass'.", [q["id"]])


def _unauthorized_reprocessing(corpus, rng, consumed):
    # MUTATION: an existing QC result shows an OOS silently invalidated and
    # re-reported as Pass with no assignable cause. Clean twin: a plain Pass.
    q = _pick(corpus["qc_results"], rng, consumed)
    if q is None:
        return None
    q["original_result"] = "Fail"
    q["original_mean"] = 93.1
    q["invalidation"] = {"reason": None, "deviation_ref": None}
    q["result"] = "Pass"
    return (f"{q['id']} ({q['test']}) shows an OOS result silently invalidated "
            f"and re-reported as Pass with no assignable cause or deviation "
            f"reference — testing into compliance.", [q["id"]])


def _unreconciled_material(corpus, rng, consumed):
    b = _pick(corpus["batch_records"], rng, consumed)
    if b is None:
        return None
    b["quantity_out_kg"] = round(b["quantity_in_kg"] * 0.80, 2)  # 20% gap
    b["waste_kg"] = round(b["quantity_in_kg"] * 0.02, 2)         # only 2% logged
    return (f"Batch {b['id']} material balance does not reconcile: "
            f"in={b['quantity_in_kg']}kg, out={b['quantity_out_kg']}kg, "
            f"waste={b['waste_kg']}kg — ~18% unaccounted, unexplained.", [b["id"]])


CATALOG = {
    "duplicate_signature":      (1, _duplicate_signature),
    "future_timestamp":         (1, _future_timestamp),
    "missing_signature":        (1, _missing_signature),
    "overlapping_operator":     (2, _overlapping_operator),
    "uninvestigated_excursion": (2, _uninvestigated_excursion),
    "orphan_capa":              (2, _orphan_capa),
    "expired_training":         (3, _expired_training),
    "wrong_capa_classification": (3, _wrong_capa_classification),
    "unlinked_investigation":   (3, _unlinked_investigation),
    "qc_variance_anomaly":      (4, _qc_variance_anomaly),
    "unauthorized_reprocessing": (4, _unauthorized_reprocessing),
    "unreconciled_material":    (4, _unreconciled_material),
}

BY_TIER = {t: [k for k, (kt, _) in CATALOG.items() if kt == t] for t in (1, 2, 3, 4)}


class Corruptor:
    def __init__(self, corpus, seed=0):
        self.corpus = corpus
        self.rng = random.Random(seed * 7919 + 1)  # decorrelate from generator
        self.consumed = set()  # record ids already used, to avoid collisions

    def apply(self, tiers: dict) -> list:
        """tiers: {1: n1, 2: n2, 3: n3, 4: n4} — how many types per tier."""
        ground_truth = []
        idx = 0
        for tier in (1, 2, 3, 4):
            want = tiers.get(tier, 0)
            pool = BY_TIER[tier][:]
            self.rng.shuffle(pool)
            for dtype in pool[:want]:
                _, fn = CATALOG[dtype]
                res = fn(self.corpus, self.rng, self.consumed)
                if res is None:
                    continue
                idx += 1
                desc, affected = res
                ground_truth.append({
                    "id": f"D{idx}", "deviation_type": dtype, "tier": tier,
                    "description": desc, "affected_ids": affected,
                })
        return ground_truth
