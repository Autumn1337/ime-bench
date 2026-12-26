"""Run the open dev split of the abbreviation suite and list what went wrong.

    python3 tools/abbrev_dev.py --adapter-cmd "python3 adapters/reference_adapter.py"

The blind split (`robust_in.abbrev`) is scored by runner.py only; read errors here instead.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BENCH_ROOT))

import runner  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--adapter-cmd", required=True)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 6)
    ap.add_argument("--limit", type=int, default=0, help="Score only the first N clauses")
    ap.add_argument("--cell", choices=runner.ABBREV_CELLS, help="List failures of this cell only")
    ap.add_argument("--show", type=int, default=40, help="Failures to list")
    ap.add_argument("--fast-dev", action="store_true", help="Single-shot batch decode for rapid dev loops (skips per-key verify)")
    args = ap.parse_args()

    manifest = json.loads((BENCH_ROOT / "suites.json").read_text(encoding="utf-8"))
    rows = runner.load_jsonl(BENCH_ROOT / manifest["dev_sets"]["abbrev"])
    if args.limit > 0:
        rows = rows[: args.limit]
    env = runner.worker_env(args.workers)
    clients = [runner.EngineClient(shlex.split(args.adapter_cmd), env=env, fast_stateless=args.fast_dev) for _ in range(args.workers)]
    try:
        caps = clients[0].capabilities
        metrics, failures = runner.eval_abbrev(clients, rows, caps.get("context", False), caps.get("fuzzy", False))
    finally:
        for c in clients:
            c.close()

    print(f"{'cell':<13}{'n':>6}{'top1':>8}{'top5':>8}{'len-viol':>10}{'full top1':>11}")
    for cell, v in metrics["cells"].items():
        print(
            f"{cell:<13}{v['n']:>6}{v['top1']:>8.1%}{v['top5']:>8.1%}"
            f"{v['length_violation_rate']:>10.1%}{v['full_top1']:>11.1%}"
        )
    print(f"mixed top1 {metrics['mixed_top1']:.1%}, mixed length violation {metrics['mixed_length_violation_rate']:.1%}\n")

    shown = [f for f in failures if args.cell in (None, f["cell"])][: args.show]
    for f in shown:
        tag = "len" if f["length_violation"] else ("top5" if f["in_top5"] else "miss")
        print(f"{f['cell']:<13}{tag:<5}{f['input']}  {f['gold']} -> {f['top1']}")


if __name__ == "__main__":
    main()
