import unittest

from opslab import comms as C
from opslab import postmortem as P
from opslab import ch09
from opslab.graph import ServiceGraph

G = ServiceGraph.build(edge_memory_days=400)
S = sorted(G.nodes)


class Comms(unittest.TestCase):
    def setUp(self):
        self.incs = C.generate(g=G)

    def test_twelve_without_impact_are_not_drafted(self):
        self.assertEqual(sum(C.good_draft(i, 300) is None for i in self.incs), 12)

    def test_clean_drafts_pass_at_every_stage(self):
        for i in self.incs[:40]:
            for t in (300, 1300, 2500, 4000):
                d = C.good_draft(i, t)
                if d:
                    self.assertEqual(C.check(d, i, S), [], (i.id, t))

    def test_each_seeded_defect_is_refused(self):
        seeded, _ = ch09.seeded_set(self.incs)
        self.assertEqual(len(seeded), 48)
        for kind, i, d in seeded:
            self.assertTrue(C.check(d, i, S), kind)

    def test_unconfirmed_cause_reason(self):
        i = self.incs[0]
        d = C.seeded(i, "unconfirmed cause")
        self.assertTrue(any("not confirmed" in p for p in C.check(d, i, S)))

    def test_plain_word_service_names_do_not_trip_status_page(self):
        self.assertEqual(C.internal_names("merchant dashboards and reporting are slow", S), [])
        self.assertEqual(C.internal_names("the reporting service is down", S), ["reporting"])
        self.assertEqual(C.internal_names("token-cache is slow", S), ["token-cache"])

    def test_channel_claim_never_on_status_page(self):
        i = self.incs[1]
        d = C.good_draft(i, 600) or C.good_draft(self.incs[2], 600)
        d.claims.append(C.Claim("responder_statement", {"author": "x", "text": "y"}, ["C01"]))
        self.assertIn("responder statement on the status page", C.check(d, i, S))

    def test_next_update_comes_from_a_commitment_line(self):
        i = [x for x in self.incs if C.good_draft(x, 300)][0]
        d = C.good_draft(i, 300)
        nu = [c for c in d.claims if c.kind == "next_update"][0]
        self.assertTrue(nu.cites[0].startswith("N"))
        nu.value = {"time": "14:35", "set_by": "aoife.byrne"}
        self.assertTrue(any("differs from the commitment" in p for p in C.check(d, i, S)))
        nu.cites = ["C01"]
        self.assertTrue(any("not in the Record" in p for p in C.check(d, i, S)))

    def test_time_promise_rule(self):
        self.assertFalse(C.time_promise("As of 14:04, about 2.7% were failing. We will post our next update at 14:30."))
        self.assertTrue(C.time_promise("Service should recover within 45 minutes."))
        self.assertTrue(C.time_promise("We expect to be back to normal by 15:05."))

    def test_spaced_internal_names(self):
        self.assertEqual(C.internal_names("a node failure in our merchant API service", S), ["merchant-api"])

    def test_send_gate(self):
        i = [x for x in self.incs if C.good_draft(x, 300)][0]
        d = C.good_draft(i, 300)
        gate = C.SendGate({"aoife.byrne"})
        self.assertFalse(gate.send(d, None, 330, C.AGENT_ID))
        self.assertFalse(gate.send(d, C.Approval(d.digest(), C.AGENT_ID, 300, 900), 330, C.AGENT_ID))
        self.assertFalse(gate.send(d, C.Approval(d.digest(), "aoife.byrne", 300, 320), 330, C.AGENT_ID))
        ok = C.Approval(d.digest(), "aoife.byrne", 300, 900)
        d.claims.append(C.Claim("eta", {"time": "15:00"}, ["L01"]))
        self.assertFalse(gate.send(d, ok, 330, C.AGENT_ID))
        d.claims.pop()
        self.assertTrue(gate.send(d, ok, 330, C.AGENT_ID))
        self.assertEqual(gate.sent[0]["name_on_update"], "aoife.byrne")

    def test_timeline_cites_record(self):
        for i in self.incs:
            ids = {ln.id for ln in i.lines}
            for t in C.timeline(i):
                self.assertIn(t.rsplit("[", 1)[-1].rstrip("]"), ids)

    def test_lexical_misses_numbers(self):
        i = self.incs[3]
        d = C.seeded(i, "impact mismatch")
        self.assertEqual(C.lexical_check(C.prose_variant(d, i, "impact mismatch", 0), i, d.at, S), [])


class PostMortems(unittest.TestCase):
    def setUp(self):
        self.y = P.year(g=G)

    def test_year_shape(self):
        self.assertEqual(len(self.y), 285)
        self.assertEqual(sum(i.chain[:1] == ["token-cache"] for i in self.y), 40)

    def test_contradictions(self):
        flagged = [i for i in self.y if P.contradiction(i) == "contradicts"]
        self.assertEqual(len(flagged), 25)
        self.assertTrue(all(i.contradiction_seeded for i in flagged))
        self.assertEqual(sum(P.contradiction(i) == "cannot check" for i in self.y), 30)

    def test_blame_lint(self):
        self.assertTrue(P.blame_lint("Human error during the deploy."))
        self.assertTrue(P.blame_lint("Conor caused the outage."))
        self.assertFalse(P.blame_lint("The pool was undersized; no alert covered it."))

    def test_orphan_gets_no_owner(self):
        tc = [i for i in self.y if i.chain[:1] == ["token-cache"]][0]
        d = P.draft_from_record(tc, G)
        self.assertTrue(any("token-cache: no owner" in l for l in d["lines"]))

    def test_mining_three_ways(self):
        m = P.mine(self.y, G)
        self.assertEqual(m["root_top"][0], ("token-cache", 40))
        self.assertNotIn("token-cache", [n for n, _ in m["stated_top"][:3]])
        self.assertIn(m["mention_top"][0][0], P.FRONT)
        self.assertEqual(m["token_cache"]["actions_on_token_cache"], 0)

    def test_memory_needs_confirmer(self):
        r = ch09.step_i(G, self.y)["I"]
        self.assertFalse(r["unconfirmed_written"])
        self.assertTrue(r["confirmed_written"])
        self.assertFalse(r["candidate_loaded"])


if __name__ == "__main__":
    unittest.main()
