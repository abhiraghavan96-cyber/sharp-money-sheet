"""Unit tests for the grading and pricing maths. Standard library only.

Run from the repository root:  python -m unittest discover -s tests -v
"""
import os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline"))
import score  # noqa: E402
import grade  # noqa: E402


class Result(unittest.TestCase):
    def pick(self, market, side, line):
        return {"market": market, "side": side, "line": line}

    def test_spread(self):
        # home -3.5, home wins by 4 -> W; by 3 -> L
        self.assertEqual(grade.result(self.pick("spread", "home", -3.5), 100, 104), "W")
        self.assertEqual(grade.result(self.pick("spread", "home", -3.5), 100, 103), "L")
        # away +3 loses by 3 -> push
        self.assertEqual(grade.result(self.pick("spread", "away", 3), 100, 103), "P")
        # away +3 loses by 2 -> W
        self.assertEqual(grade.result(self.pick("spread", "away", 3), 101, 103), "W")

    def test_total(self):
        self.assertEqual(grade.result(self.pick("total", "over", 220.5), 110, 111), "W")
        self.assertEqual(grade.result(self.pick("total", "under", 220.5), 110, 111), "L")
        self.assertEqual(grade.result(self.pick("total", "over", 221), 110, 111), "P")


class AtLine(unittest.TestCase):
    def test_same_line_is_identity(self):
        self.assertAlmostEqual(score.at_line(0.53, -3.5, -3.5, "spread", "home", "NBA"), 0.53)

    def test_spread_direction(self):
        # getting more points makes a side more likely to cover
        p = score.at_line(0.5, -3.5, -2.5, "spread", "home", "NBA")
        self.assertGreater(p, 0.5)
        p = score.at_line(0.5, -3.5, -4.5, "spread", "home", "NBA")
        self.assertLess(p, 0.5)

    def test_total_direction(self):
        self.assertGreater(score.at_line(0.5, 220.5, 219.5, "total", "over", "NBA"), 0.5)
        self.assertLess(score.at_line(0.5, 220.5, 219.5, "total", "under", "NBA"), 0.5)

    def test_round_trip(self):
        for mt, key, a, b in (("spread", "home", -3.5, -6.0), ("total", "over", 44.5, 47.0), ("total", "under", 44.5, 41.0)):
            p = score.at_line(0.47, a, b, mt, key, "NFL")
            self.assertAlmostEqual(score.at_line(p, b, a, mt, key, "NFL"), 0.47, places=6)

    def test_over_under_complement(self):
        po = score.at_line(0.52, 220.5, 224.5, "total", "over", "NBA")
        pu = score.at_line(0.48, 220.5, 224.5, "total", "under", "NBA")
        self.assertAlmostEqual(po + pu, 1.0, places=6)


class BestPrice(unittest.TestCase):
    def side(self, **kw):
        sd = {"odds": -110, "dkBreakEven": round(score.imp(-110), 4), "consensus": {"prob": 0.5, "best": {"book": "BetMGM", "odds": -102}}}
        sd.update(kw)
        return sd

    def test_picks_cheapest_and_ev(self):
        b = score.best_price(self.side(), 0.53, "NBA")
        self.assertEqual(b["venue"], "BetMGM")
        self.assertAlmostEqual(b["ev"], round(0.53 / b["breakEven"] - 1, 4))

    def test_suspect_book_price_ignored(self):
        # a book far better than consensus is treated as stale
        b = score.best_price(self.side(consensus={"prob": 0.5, "best": {"book": "BetMGM", "odds": 200}}), 0.53, "NBA")
        self.assertEqual(b["venue"], "DraftKings")

    def test_kelly_non_negative_and_capped(self):
        self.assertEqual(score.best_price(self.side(), 0.40, "NBA")["kelly"], 0)
        self.assertLessEqual(score.best_price(self.side(), 0.95, "NBA")["kelly"], score.KELLY_CAP)

    def kalshi_side(self, kbe):
        return self.side(kalshiExact=True, kalshiBreakEven=kbe, kalshiCost=kbe)

    def test_kalshi_needs_clear_edge_over_books(self):
        books = round(score.imp(-102), 4)   # BetMGM, the best book here
        self.assertNotEqual(score.best_price(self.kalshi_side(books - 0.01), 0.55, "NBA")["venue"], "Kalshi")
        self.assertEqual(score.best_price(self.kalshi_side(books - 0.025), 0.55, "NBA")["venue"], "Kalshi")


class MethodRev2(unittest.TestCase):
    def test_settings(self):
        self.assertEqual(score.SD_MARGIN["NBA"], 13.5)
        self.assertFalse(score.POST_LIMIT_ORDERS)
        self.assertEqual(score.METHOD_REV, 2)

    def test_edge_bars(self):
        self.assertEqual((score.EV_PICK, score.EV_BEST), (0.025, 0.04))
        self.assertEqual((score.EV_COLLEGE_PICK, score.EV_COLLEGE_BEST), (0.015, 0.025))


class MakerFill(unittest.TestCase):
    def setUp(self):
        self.mk = {"limit": 0.48, "strike": 3.5, "favTeam": "BOS", "status": "posted"}
        self.pick = {"gameId": "g1", "market": "spread", "side": "home", "start": "2026-12-12T01:00:00Z", "maker": self.mk}

    def game(self, ask):
        # home team BOS is the Kalshi favourite; ladder rows are [strike, bid, ask]
        return {"id": "g1", "home": "BOS", "kSpread": {"fav": "home", "q": [[3.5, ask - 0.02, ask]]}}

    def test_fills_when_ask_reaches_limit(self):
        upd = score.maker_updates({"games": [self.game(0.48)]}, {"p1": self.pick}, "2026-12-11T20:00:00Z")
        self.assertEqual(upd["p1"]["maker"]["status"], "filled")

    def test_no_fill_above_limit(self):
        upd = score.maker_updates({"games": [self.game(0.50)]}, {"p1": self.pick}, "2026-12-11T20:00:00Z")
        self.assertNotIn("p1", upd)

    def test_expires_at_start(self):
        upd = score.maker_updates({"games": [self.game(0.40)]}, {"p1": self.pick}, "2026-12-12T01:00:00Z")
        self.assertEqual(upd["p1"]["maker"]["status"], "expired")


if __name__ == "__main__":
    unittest.main()
