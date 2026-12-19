import json
import unittest

from pi_memory import dream
from pi_memory.config import Config, ModelSpec
from pi_memory.runner import ModelError
from pi_memory.sessions import Message
from tests.helpers import START

CFG = Config(None, None, None, "claude", [], [], ModelSpec("reader", "high"),
             ModelSpec("judge", "high"), 60, 10)
MESSAGES = [Message(2, "user", START, "we use **port 80**"),
            Message(5, "assistant", START, "changed to port 90, done"),
            Message(9, "user", START, "keep the old logo")]


class FakeModel:
    """Answers by model name and remembers every prompt."""

    def __init__(self, reader=(), judge=()):
        self.replies = {"reader": list(reader), "judge": list(judge)}
        self.prompts = {"reader": [], "judge": []}
        self.systems = {}

    def __call__(self, cfg, spec, system, prompt):
        self.prompts[spec.model].append(prompt)
        self.systems[spec.model] = system
        if spec.model == "reader":
            return [c for c in self.replies["reader"] if "[%s " % c["loc"] in prompt]
        return self.replies["judge"]


def cand(quote, loc):
    return {"claim": "c", "quote": quote, "loc": loc}


def verdict(loc, evidence="changed to port 90", **kw):
    return {"note_text": "port 80", "correction": "port 90", "evidence": evidence, "loc": loc, **kw}


class CheckTests(unittest.TestCase):
    def test_reader_sees_note_and_every_chunk(self):
        m = FakeModel()
        dream.check(CFG, "NOTE-TEXT", MESSAGES, ask=m)
        self.assertEqual(len(m.prompts["reader"]), 3)
        self.assertTrue(all("NOTE-TEXT" in p for p in m.prompts["reader"]))
        for text in ("port 80", "port 90", "old logo"):
            self.assertEqual(sum(text in p for p in m.prompts["reader"]), 1)

    def test_fabricated_quote_dropped(self):
        m = FakeModel([cand("changed to port 90", "L5"), cand("never said", "L9"), cand("", "L2")],
                      [verdict("L5")])
        r = dream.check(CFG, "n", MESSAGES, ask=m)
        self.assertEqual([b["quote"] for b in r.bad_quotes], ["", "never said"])
        self.assertIn("changed to port 90", m.prompts["judge"][0])
        self.assertNotIn("never said", m.prompts["judge"][0])
        self.assertEqual(r.findings, [dream.Finding("port 80", "port 90", "changed to port 90", "L5")])

    def test_quote_matching_ignores_formatting(self):
        m = FakeModel([cand("use port  80", "L2")], [])
        self.assertEqual(dream.check(CFG, "n", MESSAGES, ask=m).bad_quotes, [])

    def test_unadopted_listed(self):
        a, b = cand("changed to port 90", "L5"), cand("keep the old logo", "L9")
        r = dream.check(CFG, "n", MESSAGES, ask=FakeModel([a, b], [verdict("L5", used=[1])]))
        self.assertEqual(r.unadopted, [b])

    def test_candidates_are_numbered_for_the_judge_and_adopted_by_number(self):
        a, b = cand("changed to port 90", "L5"), cand("keep the old logo", "L9")
        m = FakeModel([a, b], [verdict("L5", used=[1, "2"])])
        r = dream.check(CFG, "n", MESSAGES, ask=m)
        self.assertEqual(r.unadopted, [])
        sent = m.prompts["judge"][0].split("<evidence>")[1].split("</evidence>")[0]
        self.assertEqual([(c["id"], c["quote"]) for c in json.loads(sent)],
                         [(1, a["quote"]), (2, b["quote"])])
        self.assertIn('"used"', m.systems["judge"])

    def test_other_claim_from_the_same_line_stays_listed(self):
        a = cand("changed to port 90", "L5")
        b = dict(cand("port 90, done", "L5"), claim="not done yet")
        c = dict(cand("port 90", "L5"), claim="another claim, quote inside the evidence")
        r = dream.check(CFG, "n", MESSAGES, ask=FakeModel([a, b, c], [verdict("L5", used=[1])]))
        self.assertEqual(r.unadopted, [b, c])

    def test_unclear_adoption_is_listed(self):
        a = cand("changed to port 90", "L5")
        for used in ({}, {"used": None}, {"used": "maybe"}, {"used": [0, 7, True, {}]}):
            with self.subTest(used=used):
                r = dream.check(CFG, "n", MESSAGES, ask=FakeModel([a], [verdict("L5", **used)]))
                self.assertEqual((len(r.findings), r.unadopted), (1, [a]))

    def replies(self, *judge):
        """A model that gives one candidate, then these judge replies in order."""
        left = list(judge)

        def ask(cfg, spec, system, prompt):
            if spec.model == "reader":
                return [cand("port 90", "L5")] if "[L5 " in prompt else []
            return left.pop(0)
        return ask, left

    def test_incomplete_finding_is_retried_once(self):
        ask, left = self.replies([{"wrong": "schema"}], [verdict("L5")])
        self.assertEqual(len(dream.check(CFG, "n", MESSAGES, ask=ask).findings), 1)
        for bad in ({"wrong": "schema"}, verdict("L5", note_text=" "), verdict("L5", correction="")):
            ask, left = self.replies([bad], [bad], [verdict("L5")])
            with self.subTest(bad=bad), self.assertRaises(ModelError):
                dream.check(CFG, "n", MESSAGES, ask=ask)
            self.assertEqual(len(left), 1)

    def test_reader_reply_without_quotes_is_an_error_not_silence(self):
        with self.assertRaises(ModelError):
            dream.check(CFG, "n", MESSAGES[:1], ask=lambda *a: [{"candidates": []}])

    def test_evidence_is_verified_but_never_dropped(self):
        m = FakeModel([cand("port 90", "L5")],
                      [verdict("L5", "changed to  port 90"), verdict("L5", "NEVER SAID"), verdict("L5", "")])
        r = dream.check(CFG, "n", MESSAGES, ask=m)
        self.assertEqual([f.verified for f in r.findings], [True, False, False])
        audited = dream.audit(CFG, "n", MESSAGES, ask=m)
        self.assertEqual([f.verified for f in audited], [True, False, False])

    def test_audit_of_a_huge_session_is_refused_without_a_call(self):
        m = FakeModel()
        huge = [Message(2, "user", START, "x" * (dream.MAX_WHOLE_CHARS + 1))]
        with self.assertRaisesRegex(ModelError, "too long"):
            dream.audit(CFG, "n", huge, ask=m)
        self.assertEqual(m.prompts["judge"], [])

    def test_no_candidates_skips_judge(self):
        m = FakeModel()
        r = dream.check(CFG, "n", MESSAGES, ask=m)
        self.assertEqual((m.prompts["judge"], r.findings), ([], []))

    def test_audit_gives_judge_whole_transcript(self):
        m = FakeModel(judge=[verdict("L5")])
        found = dream.audit(CFG, "NOTE-TEXT", MESSAGES, ask=m)
        self.assertEqual(found[0].loc, "L5")
        for text in ("NOTE-TEXT", "port 80", "old logo"):
            self.assertIn(text, m.prompts["judge"][0])
        self.assertIn("the full session transcript", m.systems["judge"])
        self.assertEqual(m.prompts["reader"], [])


if __name__ == "__main__":
    unittest.main()
