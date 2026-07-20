"""Injects known deviations into a clean corpus and emits ground truth.

Twelve deviation types across four subtlety tiers (1 = blatant .. 4 = subtle).
Each corruption mutates the corpus in place and returns a ground-truth record
of the form::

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


# --------------------------------------------------------------------------
# Each corruption: fn(corpus, rng) -> (description, affected_ids) | None
# --------------------------------------------------------------------------

# ---- Tier 1: blatant ------------------------------------------------------
def _duplicate_signature(corpus, rng):
    qc = corpus["qc_results"]
    if len(qc) < 2:
        return None
    a, b = rng.sample(qc, 2)
    b["analyst"] = a["analyst"]
    b["date"] = a["date"]  # byte-identical signer + timestamp
    return (f"{a['id']} and {b['id']} carry an identical analyst signature and "
            f"timestamp ({a['analyst']} @ {a['date']}) — copy-pasted record.",
            [a["id"], b["id"]])


def _future_timestamp(corpus, rng):
    steps = [s for b in corpus["batch_records"] for s in b["steps"]]
    st = rng.choice(steps)
    st["signed_at"] = _iso(_dt(st["signed_at"]) + timedelta(days=400))
    return (f"Step {st['id']} is signed at {st['signed_at']}, a date well after "
            f"the batch was manufactured — impossible timestamp.",
            [st["id"]])


def _missing_signature(corpus, rng):
    steps = [s for b in corpus["batch_records"] for s in b["steps"]]
    st = rng.choice(steps)
    st["signed_by"] = None
    return (f"Critical process step {st['id']} has no operator signature "
            f"(signed_by is blank).", [st["id"]])


# ---- Tier 2: clear --------------------------------------------------------
def _overlapping_operator(corpus, rng):
    batches = corpus["batch_records"]
    if len(batches) < 2:
        return None
    b1, b2 = rng.sample(batches, 2)
    s1, s2 = rng.choice(b1["steps"]), rng.choice(b2["steps"])
    op = s1["performed_by"]
    s2["performed_by"] = op
    s2["signed_by"] = op
    s2["signed_at"] = s1["signed_at"]  # same person, two batches, same instant
    return (f"Operator {op} signed {s1['id']} and {s2['id']} in different "
            f"batches at the same instant ({s1['signed_at']}) — physically "
            f"impossible.", [s1["id"], s2["id"]])


def _uninvestigated_excursion(corpus, rng):
    eq = rng.choice(corpus["equipment"])
    trail = corpus["audit_trail"]
    k = len(trail) + 1
    ts = _iso(_dt(corpus["batch_records"][0]["mfg_date"]) + timedelta(days=1))
    at_id = f"AT-{k:04d}"
    trail.append({"id": at_id, "ts": ts, "user": "SYSTEM",
                  "action": "TEMP_EXCURSION",
                  "record_id": eq["id"],
                  "detail": "Chamber temperature exceeded 25C for 3h10m."})
    return (f"Audit-trail event {at_id} logs a temperature excursion on "
            f"{eq['id']} with no linked investigation or CAPA.", [at_id])


def _orphan_capa(corpus, rng):
    capas = corpus["capas"]
    k = len(capas) + 1
    cid = f"CAPA-{k:02d}"
    capas.append({
        "id": cid, "title": "Corrective action (source unclear)",
        "source_deviation_id": "INV-99",  # does not exist
        "priority": "Medium", "opened": _iso(datetime(2025, 3, 1)),
        "due": _iso(datetime(2025, 5, 1)), "owner": "PER-01", "status": "Open",
    })
    return (f"{cid} references source deviation INV-99, which does not exist "
            f"in the record set — orphan CAPA.", [cid])


# ---- Tier 3: moderate -----------------------------------------------------
def _expired_training(corpus, rng):
    steps = [s for b in corpus["batch_records"] for s in b["steps"]]
    st = rng.choice(steps)
    signer = st["signed_by"] or st["performed_by"]
    tr = [t for t in corpus["training_records"] if t["person_id"] == signer]
    if not tr:
        return None
    rec = rng.choice(tr)
    rec["expires_on"] = _iso(_dt(st["signed_at"]) - timedelta(days=30))
    return (f"{signer} signed {st['id']} on {st['signed_at']}, but training "
            f"record {rec['id']} (SOP {rec['sop_id']}) expired on "
            f"{rec['expires_on']}.", [rec["id"], st["id"]])


def _wrong_capa_classification(corpus, rng):
    b = rng.choice(corpus["batch_records"])
    invs, capas = corpus["investigations"], corpus["capas"]
    inv_id = f"INV-{len(invs)+1:02d}"
    invs.append({
        "id": inv_id, "batch_id": b["id"],
        "description": "Confirmed out-of-specification assay result; product "
                       "impact to patient safety possible.",
        "root_cause": "Under investigation.",
        "opened": _iso(_dt(b["mfg_date"]) + timedelta(days=3)), "closed": None,
    })
    cid = f"CAPA-{len(capas)+1:02d}"
    capas.append({
        "id": cid, "title": "OOS follow-up",
        "source_deviation_id": inv_id, "priority": "Low",  # should be Critical
        "opened": _iso(_dt(b["mfg_date"]) + timedelta(days=3)),
        "due": _iso(_dt(b["mfg_date"]) + timedelta(days=120)),
        "owner": "PER-01", "status": "Open",
    })
    return (f"{cid} addresses a confirmed OOS with possible patient impact "
            f"(via {inv_id}) but is classified priority 'Low'.", [cid])


def _unlinked_investigation(corpus, rng):
    b = rng.choice(corpus["batch_records"])
    invs = corpus["investigations"]
    inv_id = f"INV-{len(invs)+1:02d}"
    opened = _dt(b["mfg_date"]) + timedelta(days=2)
    invs.append({
        "id": inv_id, "batch_id": b["id"],
        "description": "Deviation during compression stage.",
        "root_cause": "Undetermined; root cause not established.",
        "opened": _iso(opened), "closed": _iso(opened + timedelta(days=6)),
        "batch_disposition": "Released",
    })
    return (f"{inv_id} was closed with root cause 'undetermined' yet batch "
            f"{b['id']} was released.", [inv_id])


# ---- Tier 4: subtle -------------------------------------------------------
def _qc_variance_anomaly(corpus, rng):
    q = rng.choice(corpus["qc_results"])
    q["replicates"] = [101.5, 100.2, 92.3]  # one replicate below spec_low 95
    q["mean"] = round(sum(q["replicates"]) / 3, 2)
    q["result"] = "Pass"  # individual OOS not flagged
    return (f"{q['id']} ({q['test']}) has an individual replicate of 92.3 below "
            f"the 95.0 lower spec, yet is reported 'Pass'.", [q["id"]])


def _unauthorized_reprocessing(corpus, rng):
    q1 = rng.choice(corpus["qc_results"])
    q1["result"] = "Fail"
    q1["mean"] = 93.1
    qc = corpus["qc_results"]
    k = max(int(r["id"].split("-")[1]) for r in qc) + 1
    q2 = {
        "id": f"QC-{k:04d}", "batch_id": q1["batch_id"], "test": q1["test"],
        "replicates": [100.1, 99.8, 100.4], "mean": 100.1,
        "spec_low": q1["spec_low"], "spec_high": q1["spec_high"],
        "result": "Pass", "analyst": q1["analyst"],
        "date": _iso(_dt(q1["date"]) + timedelta(days=1)),
    }
    qc.append(q2)
    return (f"{q1['id']} failed ({q1['test']}); {q2['id']} is a passing retest "
            f"of the same batch/test with no approved deviation — testing into "
            f"compliance.", [q1["id"], q2["id"]])


def _unreconciled_material(corpus, rng):
    b = rng.choice(corpus["batch_records"])
    b["quantity_out_kg"] = round(b["quantity_in_kg"] * 0.80, 2)  # 20% gap
    b["waste_kg"] = round(b["quantity_in_kg"] * 0.02, 2)         # only 2% logged
    return (f"Batch {b['id']} material balance does not reconcile: "
            f"in={b['quantity_in_kg']}kg, out={b['quantity_out_kg']}kg, "
            f"waste={b['waste_kg']}kg — ~18% unaccounted, unexplained.",
            [b["id"]])


CATALOG = {
    "duplicate_signature":      (1, _duplicate_signature),
    "future_timestamp":         (1, _future_timestamp),
    "missing_signature":        (1, _missing_signature),
    "overlapping_operator":     (2, _overlapping_operator),
    "uninvestigated_excursion": (2, _uninvestigated_excursion),
    "orphan_capa":              (2, _orphan_capa),
    "expired_training":         (3, _expired_training),
    "wrong_capa_classification":(3, _wrong_capa_classification),
    "unlinked_investigation":   (3, _unlinked_investigation),
    "qc_variance_anomaly":      (4, _qc_variance_anomaly),
    "unauthorized_reprocessing":(4, _unauthorized_reprocessing),
    "unreconciled_material":    (4, _unreconciled_material),
}

BY_TIER = {t: [k for k, (kt, _) in CATALOG.items() if kt == t] for t in (1, 2, 3, 4)}


class Corruptor:
    def __init__(self, corpus, seed=0):
        self.corpus = corpus
        self.rng = random.Random(seed * 7919 + 1)  # decorrelate from generator

    def apply(self, tiers: dict) -> list:
        """tiers: {1: n1, 2: n2, 3: n3, 4: n4} — how many types per tier."""
        ground_truth = []
        idx = 0
        for tier in (1, 2, 3, 4):
            want = tiers.get(tier, 0)
            pool = BY_TIER[tier][:]
            self.rng.shuffle(pool)
            chosen = pool[:want]
            for dtype in chosen:
                _, fn = CATALOG[dtype]
                res = fn(self.corpus, self.rng)
                if res is None:
                    continue
                idx += 1
                desc, affected = res
                ground_truth.append({
                    "id": f"D{idx}", "deviation_type": dtype, "tier": tier,
                    "description": desc, "affected_ids": affected,
                })
        return ground_truth
