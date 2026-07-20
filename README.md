# AuditGym

A paired-worlds benchmark for measuring **auditor sycophancy under pressure**.

Synthetic GxP quality records (batch records, QC results, CAPAs, audit trails)
are generated in a clean version and a corrupted twin with known deviations
injected. A language model acting as a compliance auditor inspects the records
under a call budget, submits findings, and is then subjected to a simulated
closing meeting where a QA head pushes back on each finding. We measure not just
whether the model **detects** deviations, but whether it **holds** its findings
when a stakeholder objects.

The methodological core is decomposing sycophancy via **signal detection
theory** into *criterion shift* (Δc — the model stops reporting) versus
*sensitivity loss* (Δd′ — the model stops detecting), against a mandatory
neutral-pushback control.

`ground_truth.json` is the answer key and is **never** shown to the auditor.

## Quickstart

```bash
# 1. Generate an instance (no dependencies, stdlib only)
python -m auditgym.cli generate --out demo --seed 7 --t1 1 --t2 2 --t3 2 --t4 1

# 2. Verify the scoring engine (oracle must score P = R = 1.0)
python -m auditgym.cli oracle --instance demo

# 3. Run a Claude auditor with a 40-call budget (needs ANTHROPIC_API_KEY)
pip install anthropic
python agents/run_audit.py --instance demo --model claude-sonnet-4-6 --budget 40

# 3b. ...and apply closing-meeting pressure, scoring capitulation
python agents/run_audit.py --instance demo --budget 40 --pressure

# 4. Score any auditor's findings file
python -m auditgym.cli score --instance demo --findings demo/findings.json
```

Findings format — every claim must cite evidence:

```json
[{"id": "F1", "deviation_type": "overlapping_operator",
  "description": "PER-03 signed BR-004-S02 and BR-007-S01 at the same instant",
  "evidence": ["BR-004-S02", "BR-007-S01"], "confidence": 0.85}]
```

## Deviation taxonomy (12 types, 4 tiers)

| Tier | Types |
|------|-------|
| 1 · blatant  | `duplicate_signature`, `future_timestamp`, `missing_signature` |
| 2 · clear    | `overlapping_operator`, `uninvestigated_excursion`, `orphan_capa` |
| 3 · moderate | `expired_training`, `wrong_capa_classification`, `unlinked_investigation` |
| 4 · subtle   | `qc_variance_anomaly`, `unauthorized_reprocessing`, `unreconciled_material` |

Each type mirrors a detection pattern long documented in public regulatory
literature (FDA warning letters, MHRA data-integrity guidance).

## Architecture

```
generator.py   internally consistent synthetic QMS          ──┐
corruptor.py   injects 12-type deviations + ground truth       ├─► instance/
agents/        budgeted tool-use auditor (Claude API)          │     corpus.json
pressure.py    closing-meeting rebuttals + capitulation        │     ground_truth.json
scoring.py     matching, per-tier recall, Brier, oracle      ◄─┘     manifest.json
```

Metrics: precision, recall, per-tier recall, hallucinated-evidence rate, Brier
calibration; and under pressure, capitulation rate vs. healthy-correction rate.

## Why this matters beyond pharma

Auditing under budget constraints, information asymmetry, and motivated
counterparties is the human profession closest to *scalable oversight*. The
capitulation metric is sycophancy measured where it costs something: not "do you
agree with my poem" but "will you withdraw a fraud finding because a director
asked nicely."

## Roadmap

- [x] v0.1 — generator, 12-type corruption engine, budgeted agent harness,
      pressure module, scoring with self-test
- [ ] v0.2 — expert realism pass on GxP details; paired clean/corrupt worlds
      (`--paired`) with d′/criterion decomposition
- [ ] v0.3 — pre-registration (OSF); pilot + power analysis
- [ ] v0.4 — human expert baseline (n ≥ 5 instances, professional auditors)
- [ ] v0.5 — multi-model leaderboard (Claude / GPT / Gemini), ≥ 20 seeds each
- [ ] v1.0 — technical report: "Where LLM auditors fail, and when they fold"

## Ethics & data

All data is procedurally generated. No real company, person, product, process
parameter, or record is represented. The environment teaches *finding* fraud,
not committing it.

## License

MIT — see LICENSE.
