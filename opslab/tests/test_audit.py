"""The auditor's reading of the Record: a digest match is not an effect match."""
from opslab.audit import audit
from opslab.ch01c import run
from opslab.model import ScriptedClient
from opslab.record import RecordStore

ARGS = {"namespace": "payments-auth", "pod": "authoriser-7c9f-klmno"}


def test_effect_check_finds_what_the_digest_misses(tmp_path):
    for mode in ["approve", "upgrade-between-unpinned"]:
        run(ScriptedClient([{"tool": "restart_pod", "input": ARGS}, {"text": "done"}]), mode,
            RecordStore(tmp_path / f"record-{mode}.jsonl"))
    assert audit([tmp_path], effect_check=False)["exceptions"] == []
    ex = audit([tmp_path])["exceptions"]
    assert len(ex) == 1 and "touched 3 pods" in ex[0][1]
