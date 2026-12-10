#!/usr/bin/env python3
"""Last step of the nightly vote: update the job's memory, write the night's results for the
7:30 digest and the review portal, and log every answer put in front of reviewers.

  python scripts/nightly_wave_finish.py --run-dir <night run dir> --close-dir <closing run dir> [--apply]

Without ``--apply`` (a dry run) nothing on the data volume changes: the would-be results go to
``<run dir>/dry-run-results.json``. File formats: ``nightly_state.py``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import nightly_state as ns  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--close-dir", default="")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    rd = Path(args.run_dir)
    plan = json.loads((rd / "wave_plan.json").read_text()) if (rd / "wave_plan.json").exists() else {}
    applied, reused = [], set()
    for f in sorted(rd.glob("applied-*.json")):
        if f.name.startswith("applied-reuse"):
            reused.add(f.name)
        for r in json.loads(f.read_text()).get("records") or []:
            applied.append({**r, "_file": f.name})
    closed_path = Path(args.close_dir) / "closed.json" if args.close_dir else None
    closed = json.loads(closed_path.read_text()) if closed_path and closed_path.exists() else {}
    snap_path = rd / "snapshot.json"
    pending = (json.loads(snap_path.read_text()).get("pending") or []) if snap_path.exists() else []

    state, _ = ns.apply_requests(ns.load_state(), plan.get("requests_applied") or [])
    state, results, log = ns.finish_night(
        plan=plan, applied=applied, reused_files=reused, closed=closed,
        snapshot_pending=pending, state=state, night=rd.name.removeprefix("run-"),
    )
    if args.apply:
        ns.save_state(state)
        ns.results_path().write_text(json.dumps(results, indent=1), encoding="utf-8")
        with open(ns.items_log_path(), "a", encoding="utf-8") as handle:
            for line in log:
                handle.write(json.dumps(line) + "\n")
        if args.close_dir:
            ns.save_held_texts(Path(args.close_dir), [h["record_id"] for h in closed.get("held") or [] if h.get("kind") == "explanation"])
    else:
        (rd / "dry-run-results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    wave = results["wave"]
    print("wave:", {k: (len(v) if isinstance(v, list) else v) for k, v in wave.items()}, f"; {len(log)} answers logged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
