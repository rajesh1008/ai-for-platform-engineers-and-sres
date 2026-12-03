"""CLI runner for Appendix Z: Research evidence and reproducibility register."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from opslab.register_z import run_all


def find_repo_root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "04-code" / "appZ").exists():
            return p
    raise FileNotFoundError("Could not locate repository root containing 04-code/appZ")


def find_epub_text_dir(repo_root: Path) -> Path:
    for p in [repo_root, *repo_root.parents]:
        cand = p / "02-manuscript" / "epub-unpacked" / "EPUB" / "text"
        if cand.exists():
            return cand
    return repo_root / "02-manuscript"


def main() -> int:
    repo_root = find_repo_root()
    appz_dir = repo_root / "04-code" / "appZ"
    epub_text_dir = find_epub_text_dir(repo_root)

    report, events = run_all(repo_root, epub_text_dir)
    report["python_version"] = sys.version.split()[0]

    (appz_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (appz_dir / "action-record-appZ.jsonl").open("w", encoding="utf-8") as f:
        for ev in events:
            f.write(json.dumps(ev) + "\n")

    print(f"Appendix Z declared checks: {report['declared']} | passed: {report['passed']} | failed: {report['failed']}")
    z1 = report["results"]["Z1"]
    z2 = report["results"]["Z2"]
    z4 = report["results"]["Z4"]
    print(f"  Z1 units={z1['units_audited']} declared={z1['declared_count']} reports={z1['report_count']}")
    print(f"  Z2 register entries={z2['total_entries']} tiers={z2['tier_counts']}")
    print(f"  Z4 kept-failing honesty registry={z4['kept_failing_units']}/8 verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
