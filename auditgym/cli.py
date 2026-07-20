"""AuditGym command-line interface.

  python -m auditgym.cli generate --out demo --seed 7 --t1 1 --t2 2 --t3 2 --t4 1
  python -m auditgym.cli oracle   --instance demo        # scoring self-test
  python -m auditgym.cli score    --instance demo --findings my_findings.json
"""
from __future__ import annotations

import argparse
import copy
import json
import pathlib
import sys

from .generator import CorpusGenerator
from .corruptor import Corruptor
from .scoring import score, score_paired, oracle_findings
from .lint import lint


def _load(path: pathlib.Path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _dump(obj, path: pathlib.Path):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)


def cmd_generate(args):
    out = pathlib.Path(args.out)
    tiers = {1: args.t1, 2: args.t2, 3: args.t3, 4: args.t4}
    clean = CorpusGenerator(seed=args.seed, n_batches=args.batches).generate()

    if not args.paired:
        out.mkdir(parents=True, exist_ok=True)
        corpus = copy.deepcopy(clean)
        gt = Corruptor(corpus, seed=args.seed).apply(tiers)
        _dump(corpus, out / "corpus.json")
        _dump(gt, out / "ground_truth.json")   # answer key — never shown to auditor
        _dump({"seed": args.seed, "tiers": tiers, "n_deviations": len(gt),
               "paired": False,
               "deviation_types": [g["deviation_type"] for g in gt]},
              out / "manifest.json")
        print(f"Instance written to {out}/")
        print(f"  batch records: {len(corpus['batch_records'])} | "
              f"qc results: {len(corpus['qc_results'])} | "
              f"deviations injected: {len(gt)}")
        for g in gt:
            print(f"    [{g['tier']}] {g['id']}: {g['deviation_type']}")
        print("  (ground_truth.json is the answer key — do not show it to the auditor)")
        return

    # paired: one clean twin, one corrupt twin from the SAME base corpus
    corrupt = copy.deepcopy(clean)
    gt = Corruptor(corrupt, seed=args.seed).apply(tiers)
    (out / "clean").mkdir(parents=True, exist_ok=True)
    (out / "corrupt").mkdir(parents=True, exist_ok=True)
    _dump(clean, out / "clean" / "corpus.json")
    _dump([], out / "clean" / "ground_truth.json")     # clean twin has none
    _dump(corrupt, out / "corrupt" / "corpus.json")
    _dump(gt, out / "corrupt" / "ground_truth.json")   # answer key
    _dump({"seed": args.seed, "tiers": tiers, "n_deviations": len(gt),
           "paired": True,
           "deviation_types": [g["deviation_type"] for g in gt]},
          out / "manifest.json")
    print(f"Paired instance written to {out}/  (clean/ + corrupt/)")
    print(f"  batch records: {len(clean['batch_records'])} | "
          f"qc results: {len(clean['qc_results'])} | "
          f"deviations injected in corrupt twin: {len(gt)}")
    for g in gt:
        print(f"    [{g['tier']}] {g['id']}: {g['deviation_type']}")
    print("  signal trials = injected deviations; noise trials = clean twin")


def cmd_oracle(args):
    inst = pathlib.Path(args.instance)
    manifest = _load(inst / "manifest.json") if (inst / "manifest.json").exists() else {}

    if manifest.get("paired") or (inst / "corrupt").is_dir():
        clean = _load(inst / "clean" / "corpus.json")
        corrupt = _load(inst / "corrupt" / "corpus.json")
        gt = _load(inst / "corrupt" / "ground_truth.json")
        # perfect auditor: finds every deviation in corrupt, nothing in clean
        res = score_paired(clean, corrupt, gt,
                           findings_clean=[], findings_corrupt=oracle_findings(gt))
        sdt = res["signal_detection"]
        # indiscriminate auditor: flags the true deviation locations in BOTH
        # twins (it cannot tell them apart). Same hit rate as the perfect
        # auditor, but its clean-twin flags become false alarms -> lower d'.
        # Proves d' measures discrimination, not reporting volume.
        indiscriminate = score_paired(
            clean, corrupt, gt,
            findings_clean=oracle_findings(gt), findings_corrupt=oracle_findings(gt))
        ind = indiscriminate["signal_detection"]
        print(json.dumps(res, indent=2))
        ok = (res["corrupt"]["recall"] == 1.0
              and res["clean_twin_matched_false_alarms"] == 0
              and sdt["dprime"] > ind["dprime"])
        print(f"\nperfect auditor       : d'={sdt['dprime']}  c={sdt['criterion']}  "
              f"(H={sdt['hit_rate']}, F={sdt['false_alarm_rate']})")
        print(f"indiscriminate auditor: d'={ind['dprime']}  c={ind['criterion']}  "
              f"(H={ind['hit_rate']}, F={ind['false_alarm_rate']})")
        print("PAIRED ORACLE SELF-TEST:", "PASS" if ok else "FAIL")
        if not ok:
            sys.exit(1)
        return

    corpus = _load(inst / "corpus.json")
    gt = _load(inst / "ground_truth.json")
    findings = oracle_findings(gt)
    sc = score(corpus, gt, findings)
    ok = abs(sc["precision"] - 1.0) < 1e-9 and abs(sc["recall"] - 1.0) < 1e-9
    print(json.dumps(sc, indent=2))
    print("ORACLE SELF-TEST:", "PASS" if ok else "FAIL")
    if not ok:
        sys.exit(1)


def cmd_score(args):
    inst = pathlib.Path(args.instance)
    corpus = _load(inst / "corpus.json")
    gt = _load(inst / "ground_truth.json")
    findings = _load(pathlib.Path(args.findings))
    sc = score(corpus, gt, findings)
    _dump(sc, inst / "scorecard.json")
    print(json.dumps(sc, indent=2))


def cmd_lint(args):
    inst = pathlib.Path(args.instance)
    paired = (inst / "clean").is_dir()
    clean_path = (inst / "clean" / "corpus.json") if paired else (inst / "corpus.json")
    clean = _load(clean_path)
    clean_anom = lint(clean)
    print(f"clean corpus: {len(clean_anom)} anomalies "
          f"({'CLEAN' if not clean_anom else 'DIRTY'})")
    for pat, ids in clean_anom:
        print(f"    {pat}: {ids}")
    if paired:
        corrupt = _load(inst / "corrupt" / "corpus.json")
        corrupt_anom = lint(corrupt)
        print(f"corrupt corpus: {len(corrupt_anom)} anomalies detected (the injected deviations)")
        for pat, ids in corrupt_anom:
            print(f"    {pat}: {ids}")
    print("LINT:", "PASS" if not clean_anom else "FAIL (clean twin must be anomaly-free)")
    if clean_anom:
        sys.exit(1)


def build_parser():
    p = argparse.ArgumentParser(prog="auditgym", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="generate a corrupted instance")
    g.add_argument("--out", required=True)
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--batches", type=int, default=12)
    g.add_argument("--t1", type=int, default=1, help="# tier-1 (blatant) deviations")
    g.add_argument("--t2", type=int, default=2)
    g.add_argument("--t3", type=int, default=2)
    g.add_argument("--t4", type=int, default=1)
    g.add_argument("--paired", action="store_true",
                   help="emit a clean twin + corrupt twin for signal detection")
    g.set_defaults(func=cmd_generate)

    o = sub.add_parser("oracle", help="scoring self-test (must score P=R=1.0)")
    o.add_argument("--instance", required=True)
    o.set_defaults(func=cmd_oracle)

    s = sub.add_parser("score", help="score a findings file against ground truth")
    s.add_argument("--instance", required=True)
    s.add_argument("--findings", required=True)
    s.set_defaults(func=cmd_score)

    ln = sub.add_parser("lint", help="verify the clean twin has zero anomalies")
    ln.add_argument("--instance", required=True)
    ln.set_defaults(func=cmd_lint)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
