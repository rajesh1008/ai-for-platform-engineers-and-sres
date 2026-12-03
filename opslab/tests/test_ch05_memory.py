import datetime as dt

from opslab import memory as M


def test_change_supersedes_without_deleting():
    mem = M.build()
    old = [i for i in mem.items.values() if i.service == "payments-authoriser" and i.world.get("generation") == 2]
    assert old and all(i.state in ("superseded", "historical-only") for i in old)
    assert all("legacy_eviction" in i.text for i in old if i.kind == "fix" and i.symptom.startswith("p99"))


def test_staleness_keyed_on_change_not_age():
    mem = M.build()
    refunds = [i for i in mem.items.values() if i.service == "refunds"]
    assert refunds and all(i.state == "active" for i in refunds)   # old, but nothing changed


def test_provenance_never_shows_stale_unlabelled():
    r = M.evaluate("provenance")
    assert r["stale_unlabelled"] == 0
    assert M.evaluate("similarity")["stale_unlabelled"] > 0


def test_cascade_labels_failure_modes():
    assert M.evaluate("states-direct")["stale_unlabelled"] > 0
    mem = M.build()
    fm = [i for i in mem.items.values() if i.id == "FM-KES-payments-authoriser-cache"][0]
    assert fm.state == "needs-verification"


def test_historical_answered_only_without_rewrite():
    assert M.historical(M.build())["answered_with_the_old_fix"] == M.historical(M.build())["historical_queries"] > 0
    assert M.historical(M.build(destructive=True))["answered_with_the_old_fix"] == 0


def test_redaction_on_write_and_unconfirmed_refused():
    mem = M.Memory()
    it = mem.write(M.Item("x-ep", "episode", "kestrel", "refunds", "queue backlog",
                          "card 4111 1111 1111 1111 from a@example.com; KEY=kst_live_FAKE_abc; fixed", M.TODAY,
                          {}, ["record:x"], confirmed_by="on-call"))
    assert "4111" not in it.text and "a@example.com" not in it.text and "kst_live" not in it.text
    assert mem.write(M.Item("x-fix", "fix", "kestrel", "refunds", "q", "t", M.TODAY, {}, ["record:x"])) is None


def test_tenant_filter_is_hard():
    shared = M.Memory()
    for t in ("T01", "T02"):
        shared.items.update(M.build(t).items)
    got = shared.recall("refunds queue backlog", tenant="T01", today=M.TODAY, k=10)
    assert got and all(g.tenant == "T01" for g in got)


def test_shredding_marks_dependants():
    mem = M.build()
    v = next(i for i in mem.items.values() if i.kind == "fix")
    mem.change(tenant="kestrel", shredded=v.sources[0], date=M.TODAY, why="erasure")
    assert all(i.state != "active" for i in mem.items.values() if v.sources[0] in i.sources)
