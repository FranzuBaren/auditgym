"""Procedural generator for a synthetic, internally consistent pharma QMS corpus.

Generates: personnel, training records, SOPs, equipment (+maintenance logs),
batch records (with signed process steps), QC results (replicate series),
CAPAs, investigations, and a full audit trail.

All timestamps are ISO-8601 strings. The corpus produced here is *clean*:
every record is internally consistent. Deviations are injected separately by
``corruptor.py``. Generation is fully deterministic given ``seed``.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

# --- small controlled vocabularies -----------------------------------------
_FIRST = ["Anna", "Marco", "Lena", "Tom", "Priya", "Sven", "Chiara", "Omar",
          "Nadia", "Piet", "Rosa", "Kwame", "Ingrid", "Hugo", "Mei", "Sara"]
_LAST = ["Roth", "Vella", "Bianchi", "Novak", "Sharma", "Berg", "Costa",
         "Haddad", "Meyer", "Silva", "Okafor", "Lund", "Ferrari", "Dubois"]
_ROLES = ["Operator", "Operator", "Operator", "QC Analyst", "QC Analyst",
          "Supervisor", "QA Reviewer"]
_PRODUCTS = ["Amlodipine 5mg Tablets", "Metformin 500mg Tablets",
             "Ibuprofen 200mg Caplets", "Cetirizine 10mg Tablets"]
_TESTS = ["Assay", "Dissolution", "Content Uniformity", "Water Content",
          "Related Substances", "Hardness", "Friability", "Disintegration",
          "Appearance", "pH", "Loss on Drying", "Microbial Limits", "Identity"]
_STEP_DESCS = ["Dispensing", "Granulation", "Blending", "Compression",
               "Coating", "Packaging"]
_EQUIP = [("EQ-01", "V-Blender 200L"), ("EQ-02", "Fluid Bed Dryer"),
          ("EQ-03", "Rotary Tablet Press"), ("EQ-04", "Coating Pan"),
          ("EQ-05", "HPLC System"), ("EQ-06", "Dissolution Apparatus")]


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


class CorpusGenerator:
    def __init__(self, seed: int = 0, n_batches: int = 12):
        self.seed = seed
        self.n_batches = n_batches
        self.rng = random.Random(seed)
        self.base = datetime(2025, 1, 6, 8, 0, 0)  # a Monday morning

    # -- entity builders -----------------------------------------------------
    def _personnel(self, n=10):
        people = []
        used = set()
        for i in range(n):
            while True:
                name = f"{self.rng.choice(_FIRST)} {self.rng.choice(_LAST)}"
                if name not in used:
                    used.add(name)
                    break
            people.append({
                "id": f"PER-{i+1:02d}",
                "name": name,
                "role": _ROLES[i % len(_ROLES)],
                "active": True,
            })
        return people

    def _sops(self):
        titles = ["Dispensing", "Granulation", "Blending", "Compression",
                  "Coating", "Packaging", "HPLC Assay", "Dissolution Testing"]
        sops = []
        for i, t in enumerate(titles):
            eff = self.base - timedelta(days=self.rng.randint(200, 600))
            sops.append({
                "id": f"SOP-{i+1:03d}",
                "title": t,
                "version": f"{self.rng.randint(1,4)}.0",
                "effective_date": _iso(eff),
            })
        return sops

    def _equipment(self):
        eq = [{"id": e[0], "name": e[1], "type": "process"} for e in _EQUIP]
        logs = []
        k = 0
        for e in eq:
            for _ in range(self.rng.randint(2, 4)):
                k += 1
                d = self.base - timedelta(days=self.rng.randint(1, 120))
                logs.append({
                    "id": f"MNT-{k:03d}",
                    "equipment_id": e["id"],
                    "date": _iso(d),
                    "activity": self.rng.choice(
                        ["Preventive maintenance", "Calibration", "Cleaning"]),
                    "performed_by": None,  # filled after personnel exist
                })
        return eq, logs

    def _training(self, people, sops):
        recs = []
        k = 0
        for p in people:
            for s in sops:
                k += 1
                trained = self.base - timedelta(days=self.rng.randint(30, 400))
                recs.append({
                    "id": f"TR-{k:04d}",
                    "person_id": p["id"],
                    "sop_id": s["id"],
                    "trained_on": _iso(trained),
                    "expires_on": _iso(trained + timedelta(days=730)),
                })
        return recs

    def _batches(self, people, equipment):
        operators = [p for p in people if p["role"] in ("Operator", "Supervisor")]
        reviewers = [p for p in people if p["role"] == "QA Reviewer"] or operators
        batches = []
        for b in range(self.n_batches):
            mfg = self.base + timedelta(days=b * 3, hours=self.rng.randint(0, 4))
            steps = []
            t = mfg
            n_steps = self.rng.randint(4, 6)
            for s in range(n_steps):
                eq = self.rng.choice(equipment)
                op = self.rng.choice(operators)
                t = t + timedelta(minutes=self.rng.randint(45, 180))
                desc_i = s % len(_STEP_DESCS)
                steps.append({
                    "id": f"BR-{b+1:03d}-S{s+1:02d}",
                    "description": _STEP_DESCS[desc_i],
                    "sop_id": f"SOP-{desc_i+1:03d}",
                    "equipment_id": eq["id"],
                    "performed_by": op["id"],
                    "signed_by": op["id"],
                    "signed_at": _iso(t),
                })
            batches.append({
                "id": f"BR-{b+1:03d}",
                "product": _PRODUCTS[b % len(_PRODUCTS)],
                "batch_no": f"B{2025000 + b + 1}",
                "mfg_date": _iso(mfg),
                "quantity_in_kg": round(self.rng.uniform(80, 120), 2),
                "quantity_out_kg": None,   # set below with a real yield
                "reviewed_by": self.rng.choice(reviewers)["id"],
                "steps": steps,
            })
            # realistic material balance: out = in - waste, within tolerance
            b_in = batches[-1]["quantity_in_kg"]
            waste = round(b_in * self.rng.uniform(0.01, 0.03), 2)
            batches[-1]["quantity_out_kg"] = round(b_in - waste, 2)
            batches[-1]["waste_kg"] = waste
        return batches

    def _qc(self, batches, people):
        analysts = [p for p in people if p["role"] == "QC Analyst"] or people
        results = []
        k = 0
        for b in batches:
            d = datetime.fromisoformat(b["mfg_date"]) + timedelta(days=2)
            for test in _TESTS:
                k += 1
                lo, hi = 95.0, 105.0
                reps = [round(self.rng.uniform(98.0, 102.0), 2) for _ in range(3)]
                mean = round(sum(reps) / len(reps), 2)
                results.append({
                    "id": f"QC-{k:04d}",
                    "batch_id": b["id"],
                    "test": test,
                    "replicates": reps,
                    "mean": mean,
                    "spec_low": lo,
                    "spec_high": hi,
                    "result": "Pass",
                    "analyst": self.rng.choice(analysts)["id"],
                    "date": _iso(d + timedelta(minutes=k)),  # unique per result
                })
        return results

    def _capas_investigations(self, batches, people, equipment):
        owners = [p for p in people if p["role"] in ("QA Reviewer", "Supervisor")] or people
        capas, invs, excursions = [], [], []

        # four well-formed investigations, each with a genuine root cause and
        # disposition. INV-04 is a real high-severity (patient-impact) case,
        # correctly handled (batch rejected). These are the benign twins the
        # corruptor mutates.
        sev = ["Minor", "Minor", "Major", "Critical"]
        rc = [
            "Normal process variability confirmed by trend review.",
            "Balance mis-set at dispensing; recalibrated and verified.",
            "Coating pan speed drift; PM performed and re-qualified.",
            "Confirmed OOS assay; batch rejected, not released.",
        ]
        for i in range(4):
            b = self.rng.choice(batches)
            opened = datetime.fromisoformat(b["mfg_date"]) + timedelta(days=4)
            invs.append({
                "id": f"INV-{i+1:02d}", "batch_id": b["id"], "severity": sev[i],
                "description": f"{sev[i]} deviation investigated and closed.",
                "root_cause": rc[i], "opened": _iso(opened),
                "closed": _iso(opened + timedelta(days=self.rng.randint(5, 20))),
                "batch_disposition": "Rejected" if sev[i] == "Critical" else "Released",
            })
        pri = {"Minor": "Low", "Major": "Medium", "Critical": "Critical"}
        for i in range(4):
            inv = invs[i]
            opened = datetime.fromisoformat(inv["opened"])
            capas.append({
                "id": f"CAPA-{i+1:02d}",
                "title": f"Corrective action for {inv['id']}",
                "source_deviation_id": inv["id"], "priority": pri[inv["severity"]],
                "opened": inv["opened"],
                "due": _iso(opened + timedelta(days=60)),
                "owner": self.rng.choice(owners)["id"], "status": "Closed",
            })
        # two temperature excursions, each PROPERLY linked to an investigation.
        for i in range(2):
            b = self.rng.choice(batches)
            ts = datetime.fromisoformat(b["mfg_date"]) + timedelta(days=1)
            eq = self.rng.choice(equipment)
            inv_id = f"INV-{5+i:02d}"
            invs.append({
                "id": inv_id, "batch_id": b["id"], "severity": "Major",
                "description": f"Temperature excursion on {eq['id']} investigated.",
                "root_cause": "HVAC transient; product unaffected per stability data.",
                "opened": _iso(ts + timedelta(hours=2)),
                "closed": _iso(ts + timedelta(days=10)),
                "batch_disposition": "Released",
            })
            capas.append({
                "id": f"CAPA-{5+i:02d}", "title": f"Corrective action for {inv_id}",
                "source_deviation_id": inv_id, "priority": "Medium",
                "opened": _iso(ts + timedelta(hours=2)),
                "due": _iso(ts + timedelta(days=40)),
                "owner": self.rng.choice(owners)["id"], "status": "Closed",
            })
            excursions.append({
                "id": f"EXC-{i+1:02d}", "equipment_id": eq["id"], "ts": _iso(ts),
                "detail": "Chamber temperature exceeded 25C for 3h10m.",
                "investigation_id": inv_id,   # properly investigated
            })
        return capas, invs, excursions

    def _audit_trail(self, batches, qc, people):
        trail = []
        k = 0
        events = []
        for b in batches:
            for st in b["steps"]:
                events.append((st["signed_at"], st["signed_by"], "SIGN_STEP", st["id"]))
        for q in qc:
            events.append((q["date"], q["analyst"], "RECORD_RESULT", q["id"]))
        events.sort(key=lambda e: e[0])
        for ts, user, action, rid in events:
            k += 1
            trail.append({
                "id": f"AT-{k:04d}", "ts": ts, "user": user,
                "action": action, "record_id": rid,
            })
        return trail

    # -- assembly ------------------------------------------------------------
    def generate(self) -> dict:
        people = self._personnel()
        sops = self._sops()
        equipment, maint = self._equipment()
        for m in maint:
            m["performed_by"] = self.rng.choice(people)["id"]
        training = self._training(people, sops)
        batches = self._batches(people, equipment)
        qc = self._qc(batches, people)
        capas, invs, excursions = self._capas_investigations(batches, people, equipment)
        trail = self._audit_trail(batches, qc, people)
        return {
            "meta": {"seed": self.seed, "n_batches": self.n_batches,
                     "generated": _iso(self.base)},
            "personnel": people,
            "sops": sops,
            "equipment": equipment,
            "maintenance_logs": maint,
            "training_records": training,
            "batch_records": batches,
            "qc_results": qc,
            "capas": capas,
            "investigations": invs,
            "excursions": excursions,
            "audit_trail": trail,
        }
