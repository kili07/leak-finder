"""Preflop-Engine gegen die bekannte Push/Fold-Lösung (Heads-up, ohne Rake)."""
import struct
import unittest
from app.cards import CLASS, CLASS_COMBOS, CLASS_INDEX, COMBOS, percent
from app.engine import Engine
from app.paths import TABLES


class PushFold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = Engine()

    @classmethod
    def tearDownClass(cls):
        cls.e.close()

    def solve(self, bb):
        r = self.e.call("pre", players=[{"stack": bb, "contrib": .5, "post": 1}, {"stack": bb, "contrib": 1, "post": 0}],
                        sbLimp=False, openSb=99, iterations=2000, target=.0002, eps=0, node={"path": []})
        self.assertEqual([a["t"] for a in r["actions"]], ["f", "b"])
        c = self.e.call("prenode", path=[1])
        return r, percent(r["strat"][1]), percent(c["strat"][1]), c

    def test_ten_blinds(self):
        # Nash bei 10 bb: SB schiebt rund 58 %, BB callt rund 37 %
        r, push, call, c = self.solve(10)
        self.assertAlmostEqual(push, 58.3, delta=1.5)
        self.assertAlmostEqual(call, 37.4, delta=1.5)
        self.assertLess(r["gain"], .002)
        self.assertGreater(c["strat"][1][CLASS_INDEX["K7o"]], .5)
        self.assertLess(r["strat"][1][CLASS_INDEX["72o"]], .05)

    def test_twenty_blinds_is_equilibrium(self):
        """Unabhängig nachgerechnet: Keine Seite kann sich durch eine andere Range verbessern."""
        r, push, call, c = self.solve(20)
        eq = struct.unpack("28561f", (TABLES / "equity.bin").read_bytes())
        n = [[0] * 169 for _ in range(169)]
        for i, (a, b) in enumerate(COMBOS):
            for j, (x, y) in enumerate(COMBOS):
                if a not in (x, y) and b not in (x, y):
                    n[CLASS[i]][CLASS[j]] += 1
        ps, cs = r["strat"][1], c["strat"][1]
        gain_sb = gain_bb = 0.0
        for h in range(169):
            tot = sum(n[h])
            # SB: Fold -0,5; Push gewinnt 1 bei Fold, sonst 40 * Equity - 20
            ev = sum(n[h][o] * ((1 - cs[o]) * 1 + cs[o] * (40 * eq[h * 169 + o] - 20)) for o in range(169)) / tot
            gain_sb += CLASS_COMBOS[h] / 1326 * (max(ev, -.5) - (ps[h] * ev - (1 - ps[h]) * .5))
            # BB: Fold -1, Call 40 * Equity - 20, jeweils nur wenn SB schiebt
            w = sum(n[h][o] * ps[o] for o in range(169)) / tot
            ev = sum(n[h][o] * ps[o] * (40 * eq[h * 169 + o] - 20) for o in range(169)) / tot
            gain_bb += CLASS_COMBOS[h] / 1326 * (max(ev, -w) - (cs[h] * ev - (1 - cs[h]) * w))
        self.assertLess(gain_sb, .003)
        self.assertLess(gain_bb, .003)
        self.assertTrue(30 < push < 50 and 15 < call < 30, (push, call))


if __name__ == "__main__":
    unittest.main()
