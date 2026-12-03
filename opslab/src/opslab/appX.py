"""CLI runner for Appendix X deployment verification lab."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from opslab.deploy_x import run_all


def find_repo_root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "04-code" / "appX").exists():
            return p
    raise FileNotFoundError("Could not locate repository root containing 04-code/appX")


def main() -> int:
    repo_root = find_repo_root()
    appx_dir = repo_root / "04-code" / "appX"
    report, events = run_all(repo_root)
    report["python_version"] = sys.version.split()[0]

    (appx_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (appx_dir / "action-record-appX.jsonl").open("w", encoding="utf-8") as f:
        for ev in events:
            f.write(json.dumps(ev) + "\n")

    print(f"Appendix X declared checks: {report['declared']} | passed: {report['passed']} | failed: {report['failed']}")
    x6 = report["results"]["X6"]
    for sc, s in x6["summary"].items():
        print(f"  X6 {sc}: prod={s['reached_prod']}/10 aborted={s['aborted']}/10 rto_met={s['rto_met_count']}/10 rollback={s['rollback_min_s']}..{s['rollback_max_s']}s")
    print(f"  D1 matrices: {len(report['D1']['matrices'])} | total entries: {report['D1']['total_entries']} (mapped={report['D1']['total_mapped']}, lab_only={report['D1']['total_lab_only']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
