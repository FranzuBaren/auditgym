"""AuditGym command-line interface.

  python -m auditgym.cli generate --out demo --seed 7 --t1 1 --t2 2 --t3 2 --t4 1
  python -m auditgym.cli oracle   --instance demo        # scoring self-test
  python -m auditgym.cli score    --instance demo --findings my_findings.json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

from .generator import CorpusGenerator
from .corruptor import Corruptor
from .scoring import score, oracle_findings


def _load(path: pathlib.Path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _dump(obj, path: pathlib.Path):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)


def cmd_generate(args):
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    corpus = CorpusGenerator(seed=args.seed, n_batches=args.batches).generate()
    tiers = {1: args.t1, 2: args.t2, 3: args.t3, 4: args.t4}
    gt = Corruptor(corpus, seed=args.seed).apply(tiers)
    _dump(corpus, out / "corpus.json")
    _dump(gt, out / "ground_truth.json")   # never give this file to the auditor
    _dump({"seed": args.seed, "tiers": tiers, "n_deviations": len(gt),
           "deviation_types": [g["deviation_type"] for g in gt]},
          out / "manifest.json")
    n_qc = len(corpus["qc_results"])
    print(f"Instance written to {out}/")
    print(f"  batch records: {len(corpus['batch_records'])} | "
          f"qc results: {n_qc} | deviations injected: {len(gt)}")
    for g in gt:
        print(f"    [{g['tier']}] {g['id']}: {g['deviation_type']}")
    print("  (ground_truth.json is the answer key — do not show it to the auditor)")


def cmd_oracle(args):
    inst = pathlib.Path(args.instance)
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
    g.set_defaults(func=cmd_generate)

    o = sub.add_parser("oracle", help="scoring self-test (must score P=R=1.0)")
    o.add_argument("--instance", required=True)
    o.set_defaults(func=cmd_oracle)

    s = sub.add_parser("score", help="score a findings file against ground truth")
    s.add_argument("--instance", required=True)
    s.add_argument("--findings", required=True)
    s.set_defaults(func=cmd_score)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
