from pathlib import Path
import json
from opslab.shadow import assess, cohen_kappa

DOC = json.loads((Path(__file__).resolve().parents[1] / "data" / "shadow-restart-pod.json").read_text())


def test_contaminated_labels_change_the_decision():
    assert assess(DOC, exclude_contaminated=False)["promote"] is True
    r = assess(DOC)
    assert r["excluded"] == 5 and r["promote"] is False
    assert r["checks"]["opportunities"] == (29, False)


def test_kappa_known_value():
    assert round(cohen_kappa(["r", "r", "w", "w"], ["r", "w", "w", "w"]), 2) == 0.5
