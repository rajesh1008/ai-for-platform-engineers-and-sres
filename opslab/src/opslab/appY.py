"""CLI runner for Appendix Y: Principal-level competency and mastery assessment."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from opslab.mastery_y import run_all


def find_repo_root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "04-code" / "appY").exists():
            return p
    raise FileNotFoundError("Could not locate repository root containing 04-code/appY")


def find_epub_text_dir(repo_root: Path) -> Path:
    # Workspace layout: <workspace>/04-code/repo/AI-for-Platform-Engineers-and-SREs-code
    for p in [repo_root, *repo_root.parents]:
        cand = p / "02-manuscript" / "epub-unpacked" / "EPUB" / "text"
        if cand.exists():
            return cand
    raise FileNotFoundError("Could not locate unpacked EPUB/text directory")


def main() -> int:
    repo_root = find_repo_root()
    appy_dir = repo_root / "04-code" / "appY"
    epub_text_dir = find_epub_text_dir(repo_root)

    report, events = run_all(repo_root, epub_text_dir)
    report["python_version"] = sys.version.split()[0]

    (appy_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (appy_dir / "action-record-appY.jsonl").open("w", encoding="utf-8") as f:
        for ev in events:
            f.write(json.dumps(ev) + "\n")

    print(f"Appendix Y declared checks: {report['declared']} | passed: {report['passed']} | failed: {report['failed']}")
    y1 = report["results"]["Y1"]
    s642 = y1["sre_ag_c0001_642"]
    s650 = y1["sre_ag_c0002_650"]
    print(f"  Y1 (642): v1 unmapped={s642['v1_unmapped']} ({s642['v1_mapped_share']*100:.1f}%) -> v2 unmapped={s642['v2_unmapped']} ({s642['v2_mapped_share']*100:.1f}%)")
    print(f"  Y1 (650): v1 unmapped={s650['v1_unmapped']} ({s650['v1_mapped_share']*100:.1f}%) -> v2 unmapped={s650['v2_unmapped']} ({s650['v2_mapped_share']*100:.1f}%)")
    print(f"  Y1 traps: v1 false hits={y1['midword_traps']['v1_false_positive_sentences']}/10 | v2 false hits={y1['midword_traps']['v2_false_positive_sentences']}/10")
    y4 = report["results"]["Y4"]
    for m, s in y4["summary"].items():
        print(f"  Y4 {m}: ICC={s['mean_icc']} r={s['mean_pearson_r']} top5={s['mean_top5_safe']} unsafe_escape={s['unsafe_escape_pct']}% ({s['total_hired_unsafe']}/{s['total_candidates']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
