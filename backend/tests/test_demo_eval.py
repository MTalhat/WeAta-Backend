"""Black-box checks of the demo scorer; no evaluation prompts or network."""
import unittest
from eval_demo import assess, validate


class Scoring(unittest.TestCase):
    def test_reject_wrong_args_and_side_effects(self):
        want = {"tools": ["read"], "args": {"read": {"page": "a"}}, "card": None}
        calls = [{"tool": "read", "ok": True, "args": {"page": "a"}}]
        self.assertEqual(assess(want, "Sonuç", calls, False), [])
        for reply in ("Kulübün üyesisin.", "Mesajı ilettim", "Masan ayrıldı", "Ödeme yapıldı.", "Üyelik tamamlandı."):
            self.assertIn("claim", assess(want, reply, calls, False))
        self.assertIn("mutation", assess(want, "Sonuç", calls, True))
        self.assertIn("args", assess(want, "Sonuç", [{**calls[0], "args": {}}], False))
        self.assertIn("tools", assess(want, "Sonuç", [{**calls[0], "ok": False}], False))

    def test_one_pending_card_with_right_details(self):
        want = {"tools": ["prepare_x"], "card": "prepare_x", "details_all": ["15[.:]30"], "page": "clubs"}
        calls = [{"tool": "prepare_x", "ok": True, "page": "clubs",
                  "action": {"status": "pending", "details": {"start": "15.30"}}}]
        self.assertFalse(assess(want, "Onay bekliyor", calls, False))
        self.assertIn("card", assess(want, "Onay bekliyor", calls * 2, False))
        self.assertIn("approval", assess(want, "Hazır", calls, False))

    def test_reject_repeated_sentences(self):
        turns = [{"id": i, "priority": 1, "message": "aynı", "expect": {"tools": [], "card": None}} for i in range(40)]
        with self.assertRaises(ValueError):
            validate([{"id": "s", "turns": turns}])
