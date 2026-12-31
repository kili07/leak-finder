"""Import, Auswertung, Datenbank und Server mit erfundenen Händen."""
import http.client
import io
import json
import os
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from http.server import ThreadingHTTPServer

TMP = tempfile.TemporaryDirectory()
os.environ["GP_DB"] = os.path.join(TMP.name, "test.db")
os.environ["LEAKFINDER_DATA_DIR"] = TMP.name      # nie die echten Daten anfassen

from app import analyze as A  # noqa: E402
from app import server, stats  # noqa: E402
from app.cards import card, combo, parse_range, percent  # noqa: E402
from app.db import DB, fees_back, unpack  # noqa: E402
from app.engine import Engine  # noqa: E402
from app.parser import parse_text  # noqa: E402

# Heads-up, 15 bb: Hero callt am River mit dem schlechteren Blatt
HU = """Poker Hand #SY9000000001: Hold'em No Limit ($0.01/$0.02) - 2026/03/02 18:00:00
Table 'Test' 6-max Seat #1 is the button
Seat 1: aaaa1111 ($0.3 in chips)
Seat 2: Hero ($0.3 in chips)
aaaa1111: posts small blind $0.01
Hero: posts big blind $0.02
*** HOLE CARDS ***
Dealt to aaaa1111 
Dealt to Hero [9h 9c]
aaaa1111: raises $0.02 to $0.04
Hero: calls $0.02
*** FLOP *** [Qs 7d 2h]
Hero: checks
aaaa1111: bets $0.04
Hero: calls $0.04
*** TURN *** [Qs 7d 2h] [3c]
Hero: checks
aaaa1111: checks
*** RIVER *** [Qs 7d 2h 3c] [Kd]
Hero: checks
aaaa1111: bets $0.08
Hero: calls $0.08
aaaa1111: shows [Qh Jh] (a pair of Queens)
Hero: shows [9h 9c] (a pair of Nines)
*** SHOWDOWN ***
aaaa1111 collected $0.31 from pot
*** SUMMARY ***
Total pot $0.32 | Rake $0.01 | Jackpot $0 | Bingo $0 | Fortune $0 | Tax $0
Board [Qs 7d 2h 3c Kd]
Seat 1: aaaa1111 (button) showed [Qh Jh] and won ($0.31) with a pair of Queens
Seat 2: Hero (big blind) showed [9h 9c] and lost with a pair of Nines
"""
# Sechs Spieler, Hero foldet AA vor dem Flop: das muss ein grober Fehler sein
AA = """Poker Hand #SY9000000002: Hold'em No Limit ($0.01/$0.02) - 2026/03/02 18:05:00
Table 'Test' 6-max Seat #1 is the button
Seat 1: aaaa1111 ($2 in chips)
Seat 2: bbbb1111 ($2 in chips)
Seat 3: cccc1111 ($2 in chips)
Seat 4: Hero ($2 in chips)
Seat 5: dddd1111 ($2 in chips)
Seat 6: eeee1111 ($2 in chips)
bbbb1111: posts small blind $0.01
cccc1111: posts big blind $0.02
*** HOLE CARDS ***
Dealt to Hero [Ah Ad]
Hero: folds
dddd1111: folds
eeee1111: folds
aaaa1111: folds
bbbb1111: folds
Uncalled bet ($0.01) returned to cccc1111
*** SHOWDOWN ***
cccc1111 collected $0.02 from pot
*** SUMMARY ***
Total pot $0.02 | Rake $0 | Jackpot $0 | Bingo $0 | Fortune $0 | Tax $0
Seat 1: aaaa1111 (button) folded before Flop
Seat 2: bbbb1111 (small blind) folded before Flop
Seat 3: cccc1111 (big blind) collected ($0.02)
Seat 4: Hero folded before Flop
Seat 5: dddd1111 folded before Flop
Seat 6: eeee1111 folded before Flop
"""


class Parser(unittest.TestCase):
    def test_reads_to_the_cent(self):
        good, bad = parse_text(HU + "\n\n" + AA)
        self.assertEqual((len(good), len(bad)), (2, 0))
        h = good[0][0]
        hero = next(p for p in h["players"] if p["hero"])
        self.assertEqual((hero["pos"], hero["net"], h["pot"], h["fees"]["rake"]), ("BB", -16, 32, 1))
        self.assertEqual(sum(p["net"] for p in h["players"]) + sum(h["fees"].values()), 0)

    def test_missing_small_blind(self):
        t = AA.replace("bbbb1111: posts small blind $0.01\n", "").replace("cccc1111: posts big blind", "bbbb1111: posts big blind")
        t = t.replace("Uncalled bet ($0.01) returned to cccc1111\n", "").replace("bbbb1111: folds\n", "cccc1111: folds\n").replace("cccc1111 collected", "bbbb1111 collected")
        t = t.replace("bbbb1111 (small blind) folded before Flop", "bbbb1111 (big blind) collected ($0.02)").replace("cccc1111 (big blind) collected ($0.02)", "cccc1111 folded before Flop")
        good, bad = parse_text(t)
        self.assertEqual(bad, [])
        self.assertEqual([p["pos"] for p in good[0][0]["players"]], ["BTN", "BB", "UTG", "LJ", "HJ", "CO"])

    def test_judge_and_find_act(self):
        from app.db import find_act, judge
        A = [dict(t="f", to=0, ev=0., freq=.1), dict(t="c", to=4, ev=1., freq=.4), dict(t="b", to=12, ev=1.5, freq=.5), dict(t="b", to=20, ev=.2, freq=0.)]
        d = dict(street=0, pot=10, detail=dict(actions=A))
        self.assertEqual([find_act(A, k) for k in ("f", "c", "x", "b11.5", "b20", "b40")], [0, 1, None, 2, 3, None])
        self.assertEqual([judge(d, i)[2] for i in range(4)], [0, 2, 1, 0])
        A[1].update(ev=1.4)
        self.assertEqual([judge(d, i)[2] for i in range(4)], [0, 2, 2, 0])
        A[1].update(ev=1., freq=.4)
        d["pot"] = 10
        self.assertAlmostEqual(judge(d, 0)[1], 1.5)

    def test_leak_conclusion(self):
        from app.stats import _tendency, leak_head, leak_sure
        mk = lambda d, spot="vs_bet", street=1: dict(n=len(d), spot=spot, street=street, per=.2, tend=_tendency(d))
        call = mk([[-.5, .5, 0]] * 40 + [[0, 0, 0]] * 30)
        self.assertEqual((leak_head(call), leak_sure(call)[0]), ("Du callst zu viel und foldest zu wenig", 3))
        self.assertIn("zu wenig Fälle", leak_head(mk([[-1, 1, 0]] * 3)))
        few = mk([[-1, 1, 0]] * 6, "rfi", 0)
        self.assertEqual((leak_head(few), leak_sure(few)[0]), ("Bisher limpst du zu viel und foldest zu wenig", 1))
        noise = mk([[0, 1, -1], [0, -.8, .8]] * 15, "cbet")
        self.assertEqual(leak_sure(noise)[0], 1)
        self.assertIn("checkst du zu viel und setzt zu wenig", leak_head(noise))

    def test_translations(self):
        """Jede Sprache hat zu jedem englischen Eintrag einen eigenen, mit gleich vielen Platzhaltern."""
        import re
        D = {}
        for lang in ("en", "es", "it", "ru"):
            rows = [x.split(" => ") for x in (Path(__file__).parent.parent / "static" / f"{lang}.js").read_text(encoding="utf-8").splitlines() if " => " in x and not x.startswith("//")]
            self.assertTrue(all(len(r) == 2 and r[1].strip() for r in rows), lang)
            for de, tr in rows:
                self.assertEqual(de.count("{}"), len(re.findall(r"\{\d?\}", tr)), (lang, de))
            D[lang] = {r[0] for r in rows}
        for lang in ("es", "it", "ru"):
            self.assertEqual(D["en"] - D[lang] - {"{} ({})"}, set(), lang)

    def test_close_is_no_mistake(self):
        """Knappe Entscheidungen kosten nichts und gelten überall als gut, echte Fehler bleiben Fehler."""
        from app.analyze import grade
        from app.stats import explain
        A = [dict(t="f", to=0, ev=0., freq=.0, range=.3), dict(t="c", to=4, ev=1.4, freq=.1, range=.3), dict(t="b", to=12, ev=1.6, freq=.9, range=.4)]
        d = dict(street=1, spot="vs_bet", pos="BB", pot=20, call=4, behind=90, mine=0, action=1, detail=dict(kind="post", actions=A, equity=.5, rangeEq=.5, meta=dict(expl=.2, players=2)))
        grade(d)
        self.assertEqual((d["loss"], d["grade"]), (0, 1))
        self.assertIn("Knapp: Call liegt nur 0,20 bb hinter", explain(d)[0])
        d["action"] = 0
        grade(d)
        self.assertAlmostEqual(d["loss"], 1.6)
        self.assertGreaterEqual(d["grade"], 3)

    def test_fragile_bluff(self):
        """Riesiger Bluff mit winzigem Vorteil ist nicht die beste Aktion, eine starke Hand oder ein klarer Vorteil schon."""
        from app.db import CLOSE, WRONG, best_of, judge
        A = [{"t": "f", "to": 0, "freq": 0, "ev": 0}, {"t": "c", "to": 6, "freq": 0, "ev": -6}, {"t": "b", "to": 83.5, "freq": 1, "ev": 1.63}]
        d = {"street": 3, "pot": 30, "call": 6, "behind": 83.5, "detail": {"actions": A, "equity": 0}}
        self.assertEqual(best_of(d), 0)
        self.assertEqual([judge(d, i)[2] for i in range(3)], [CLOSE, WRONG, CLOSE])
        self.assertEqual(best_of({**d, "detail": {"actions": A, "equity": .8}}), 2)
        self.assertEqual(best_of({**d, "detail": {"actions": [*A[:2], {**A[2], "ev": 9}], "equity": 0}}), 2)

    def test_why(self):
        from app.cards import card
        from app.why import bucket, draws, own_hand
        c = lambda s: [card(x) for x in s.split()]
        for hole, board, k in [("Ah Kd", "As 7c 2d", 1), ("7h 7d", "As 7c 2d", 3), ("Ah 7d", "As 7c 2d", 2), ("Qh Jd", "7s 7c 2d", 0), ("Ah 3d", "As 7c 7d", 1),
                               ("Ah 7d", "As 7c 7h", 6), ("6d 7d", "Ts Qc 8h Jh 9s", 0), ("Kd 2d", "Ts Qc 8h Jh 9s", 4), ("Ah 2h", "Kh 9h 3h", 5)]:
            self.assertEqual(bucket(c(hole), c(board)), k, (hole, board))
        self.assertEqual(draws(c("9c 7c"), c("Tc Js Ac")), (True, 1))
        self.assertEqual(draws(c("9h 8d"), c("Tc 7s 2c")), (False, 2))
        self.assertEqual(own_hand(c("Js Tc"), c("7s Qd Jh")), "das zweite Paar mit Zehn als Beikarte")

    def test_rank_hand(self):
        from app.db import rank_hand
        want = {"Ah Kh Qh Jh Th 2c 2d": 9, "5h 4h 3h 2h Ah Kd Kc": 8, "9s 8s 7s 6s 5s 9h 9d": 8, "9s 9h 9d 9c 2h 3h 4h": 7, "9s 9h 9d 2c 2h 3h 3d": 6,
                "9s 9h 9d 2c 2h 2d 5s": 6, "Ah Kh 9h 4h 2h 3c 5d": 5, "Ah 2c 3d 4s 5h Kd Kc": 4, "9s 8h 7d 6c 5h Ks Kd": 4, "9s 9h 9d 2c 3h 7h Kd": 3,
                "9s 9h 2d 2c 3h 3s Kd": 2, "9s 9h 2d 4c 6h": 1, "As Kh 2d 4c 6h": 0, "Ks Ah 2d 3c 4h": 0}
        for k, v in want.items():
            self.assertEqual(rank_hand(k.split()), v, k)

    def test_opp_type(self):
        from app.db import opp_type
        self.assertEqual([opp_type(*x) for x in ((9, 9, 9), (39, 7, 4), (26, 15, 2), (36, 14, 12), (49, 10, 6), (30, 8, 5))],
                         [None, "tight", "call", "raise", "normal", "normal"])

    def test_result_without_rake(self):
        """Ohne Abzüge ist Poker ein Nullsummenspiel: Die Ergebnisse aller Spieler ergeben zusammen 0."""
        for text in (AA, HU):
            h = parse_text(text)[0][0][0]
            tot = 0.0
            for p in h["players"]:
                q = dict(h, players=[dict(x, hero=x["name"] == p["name"]) for x in h["players"]])
                tot += p["net"] / h["bb"] + fees_back(q)
            self.assertAlmostEqual(tot, 0, places=6)

    def test_wrong_sum_is_rejected(self):
        good, bad = parse_text(HU.replace("collected $0.31", "collected $0.35"))
        self.assertEqual((len(good), len(bad)), (0, 1))

    def test_ranges(self):
        r = parse_range("AA-TT, AKs, KTo+, 76s:0.5")
        self.assertAlmostEqual(sum(r), 5 * 6 + 4 + 3 * 12 + 2, delta=.01)
        with self.assertRaises(ValueError):
            parse_range("AX, foo")


class Analysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = Engine()
        cls.db = DB(os.path.join(TMP.name, "a.db"))

    @classmethod
    def tearDownClass(cls):
        cls.e.close()
        cls.db.close()

    def run_hand(self, text):
        h = parse_text(text)[0][0][0]
        sv, rake = A.Solver(self.e, self.db), A.rake_for(h, self.db.settings())
        S, d = A.walk_preflop(h, sv, rake)
        if not S["folded"][S["hero"]]:
            d += A.walk_postflop(h, S, sv, rake)[0]
        for x in d:
            A.grade(x)
        return d

    def test_folding_aces_is_a_blunder(self):
        d = self.run_hand(AA)
        self.assertEqual(len(d), 1)
        self.assertGreater(d[0]["loss"], 1)
        self.assertEqual(d[0]["grade"], 4)

    def test_every_decision_is_rated(self):
        d = self.run_hand(HU)
        self.assertEqual([(x["street"], x["played"]["t"]) for x in d],
                         [(0, "c"), (1, "x"), (1, "c"), (2, "x"), (3, "x"), (3, "c")])
        for x in d:
            self.assertGreaterEqual(x["loss"], 0)
            self.assertAlmostEqual(sum(a["freq"] for a in x["detail"]["actions"]), 1, delta=.01)
            self.assertTrue(stats.explain(x))
            if x["street"]:
                self.assertLess(x["detail"]["meta"]["expl"], 1.5)
        self.assertLess(d[0]["loss"], .5)    # Call ist gut, bei 15 bb ist All-in noch etwas besser
        self.assertLess(d[2]["loss"], .1)    # auch am Flop gegen halben Pot


    # ---- Fälle aus der unabhängigen Prüfung
    def hand(self, stacks, acts, cards="Ah 5h", board=(), straddle=0):
        """Sechs Plätze ab UTG, Beträge in bb. acts: (Platz, Art, Ziel, all-in)"""
        pos = ["UTG", "HJ", "CO", "BTN", "SB", "BB"]
        hero = next(i for i, s in enumerate(stacks) if isinstance(s, str))
        ps = [dict(name=p, pos=p, stack=int(float(s) * 100), hero=i == hero, cards=cards.split() if i == hero else None)
              for i, (p, s) in enumerate(zip(pos, stacks))]
        A_ = [dict(p="SB", s=0, t="post", amt=50, to=50), dict(p="BB", s=0, t="post", amt=100, to=100)]
        if straddle:
            A_.append(dict(p="UTG", s=0, t="post", amt=straddle * 100, to=straddle * 100))
        for st, p, t, to, *ai in acts:
            A_.append(dict(p=p, s=st, t=t, to=int(to * 100), amt=0, **({"allin": True} if ai else {})))
        return dict(players=ps, actions=A_, bb=100, hero=pos[hero], board=list(board), type="cash")

    def pre(self, h):
        sv = A.Solver(self.e, self.db)
        return A.walk_preflop(h, sv, A.rake_for(h, self.db.settings()))

    def test_covering_jam_uses_real_stacks(self):
        f = [(0, "UTG", "f", 0), (0, "HJ", "f", 0), (0, "CO", "f", 0)]
        a = self.pre(self.hand([100, 100, 100, "100", 10, 10], f + [(0, "BTN", "b", 55, 1)]))[1][0]
        b = self.pre(self.hand([100, 100, 100, "10", 10, 10], f + [(0, "BTN", "b", 10, 1)]))[1][0]
        for x in (a, b):
            A.grade(x)
            self.assertLess(x["loss"], .1)

    def test_short_jam_range_is_wide_and_pot_is_capped(self):
        f = [(0, "UTG", "f", 0), (0, "HJ", "f", 0), (0, "CO", "f", 0)]
        S, d = self.pre(self.hand([100, 100, 100, 5, 100, "100"], f + [(0, "BTN", "b", 5, 1), (0, "SB", "f", .5), (0, "BB", "c", 5)]))
        self.assertGreater(percent(S["range"][3]), 30)
        S, d = self.pre(self.hand([100, 100, 100, 100, 100, "10"], f + [(0, "BTN", "b", 100, 1), (0, "SB", "f", .5), (0, "BB", "c", 10, 1)]))
        self.assertAlmostEqual(d[0]["pot"], 11.5)
        self.assertAlmostEqual(d[0]["call"], 9)

    def test_strategy_fits_ev_after_rare_bets(self):
        """Seltene Einsätze des Gegners: Strategie und EV müssen zur selben Range gehören."""
        acts = [(0, "UTG", "f", 0), (0, "HJ", "f", 0), (0, "CO", "f", 0), (0, "BTN", "b", 2.5), (0, "SB", "f", .5), (0, "BB", "c", 2.5),
                (1, "BB", "b", 4.6), (1, "BTN", "c", 4.6), (2, "BB", "x", 0), (2, "BTN", "x", 0), (3, "BB", "b", 11.3), (3, "BTN", "f", 0)]
        h = self.hand([40, 40, 40, "40", 40, 40], acts, "Jc 4s", ["8c", "5h", "Qd", "2s", "9d"])
        sv, rake = A.Solver(self.e, self.db), A.rake_for(h, self.db.settings())
        S, _ = A.walk_preflop(h, sv, rake)
        d = A.walk_postflop(h, S, sv, rake)[0]
        self.assertEqual([x["spot"] for x in d], ["vs_bet", "stab", "vs_bet"])
        for x in d:
            z = x["detail"]["actions"]
            self.assertLess(max(q["ev"] for q in z) - sum(q["ev"] * q["freq"] for q in z), .02 * x["pot"])

    def test_straddle_is_reported_in_blinds(self):
        acts = [(0, "HJ", "f", 0), (0, "CO", "f", 0), (0, "BTN", "b", 5), (0, "SB", "f", .5), (0, "BB", "c", 5), (0, "UTG", "f", 2)]
        S, d = self.pre(self.hand([200, 200, 200, 200, 200, "200"], acts, straddle=2))
        self.assertAlmostEqual(d[0]["pot"], 8.5)
        self.assertAlmostEqual(d[0]["call"], 4)
        self.assertAlmostEqual(d[0]["played"]["to"], 5)

    def test_side_pots(self):
        p = A.side_pots({"A": 5, "B": 20, "H": 20, "X": 2}, ["A", "B", "H"], 1)
        self.assertEqual([(round(x["amt"], 2), x["in"]) for x in p], [(18, [0, 1, 2]), (30, [1, 2])])
        one = lambda t: [1.0 if c == t else 0.0 for c in range(1326)]
        ix = lambda a, b: combo(card(a), card(b))
        r = self.e.call("post", board=["2c", "7d", "9h", "Ts", "3d"], pot=48, pots=p, line=[], last=2, iterations=50, check=50, target=.01,
                        rake={"pct": 0}, sizes=[[{"bet": [], "raise": [], "max": 1, "allin": 0}] * 3] * 3,
                        players=[{"stack": s, "range": one(ix(*c))} for s, c in ((0, ("Tc", "Td")), (50, ("9c", "9d")), (50, ("Ah", "Kh")))])
        for got, want in zip(r["evs"], (18, 30, 0)):
            self.assertAlmostEqual(got, want, delta=.05)


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = server.App()
        server.Handler.app = cls.app
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.app.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.app.worker.close()
        cls.app.worker.join(10)
        cls.app.study.post and cls.app.study.post.close()
        cls.srv.server_close()
        cls.app.db.close()

    def call(self, path, body=None, **head):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=120)
        c.request("GET" if body is None else "POST", path, body, head)
        r = c.getresponse()
        b = r.read()
        c.close()
        return r.status, json.loads(b) if "json" in r.headers["Content-Type"] else b

    def test_flow(self):
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("a.txt", HU)
            f.writestr("b.txt", AA)
        self.assertEqual(self.call("/api/import", z.getvalue(), **{"X-Name": "x.zip"})[1]["neu"], 2)
        self.assertEqual(self.call("/api/import", HU.encode())[1]["doppelt"], 1)
        for _ in range(900):
            if not self.call("/api/state")[1]["offen"]:
                break
            time.sleep(.5)
        self.assertEqual(self.call("/api/state")[1]["fertig"], 2)
        o = self.call("/api/overview")[1]
        self.assertAlmostEqual(o["net"], -8)
        self.assertEqual(o["decisions"], 6)   # der Flop-Check hat im Baum keine Alternative
        self.assertGreater(o["loss"], 1)
        s, h = self.call("/api/hand?id=SY9000000001")
        self.assertEqual((s, len(h["decisions"])), (200, 5))
        self.assertEqual(self.call("/api/hands?grade=4")[1]["n"], 1)
        self.assertEqual(self.call("/api/start?id=SY9000000001&street=3")[1]["board"], ["Qs", "7d", "2h", "3c", "Kd"])
        # Üben: Themen und Sessions decken alles ab, neue Aufgaben kommen vor Wiederholungen, die Historie zählt mit
        L = self.call("/api/lobby")[1]
        pool = self.call("/api/practice")[1]["pool"]
        self.assertGreater(pool, 1)
        for part in ("topics", "days"):
            self.assertEqual(sum(len(x["states"]) for x in L[part]), pool)
            self.assertAlmostEqual(sum(x["lost"] for x in L[part]), L["all"]["lost"])
        R = self.call("/api/round")[1]["tasks"]
        self.assertEqual(len({(t["hand"], t["idx"]) for t in R}), min(10, pool))
        for t in R:
            x = self.call(f"/api/train?hand={t['hand']}&idx={t['idx']}")[1]
            A_ = x["hand"]["decisions"][x["idx"]]["detail"]["actions"]
            worst = min(range(len(A_)), key=lambda i: A_[i]["ev"])
            self.assertEqual((t["state"], x["last"]), ("new", None))
            self.assertEqual(self.call("/api/train/answer", json.dumps(dict(hand=t["hand"], idx=t["idx"], action=worst)))[0], 200)
        p = self.call("/api/practice")[1]
        self.assertEqual((p["all"]["n"], p["new"]), (len(R), pool - len(R)))
        self.assertEqual(self.call("/api/lobby")[1]["all"]["states"].count("wrong"), p["wrong"])
        self.assertEqual(self.call("/api/round?kind=wrong")[0], 200 if p["wrong"] else 400)
        for u in [f"kind=topic&id={x['id']}" for x in L["topics"] if x["states"]] + [f"kind=day&id={x['day']}" for x in L["days"]]:
            self.assertTrue(self.call("/api/round?" + u)[1]["tasks"])
        self.assertEqual(self.call("/api/round?kind=day&id=1999-01-01")[0], 400)
        self.assertEqual(self.call("/api/round?kind=topic&id=x")[0], 400)
        self.assertEqual(self.call("/api/train/answer", json.dumps(dict(hand=R[0]["hand"], idx=R[0]["idx"], action=99)))[0], 400)

    def test_plan(self):
        """Ziel-Ranges: ohne Datei leer, sonst unverändert aus der Datei."""
        p, old = Path(TMP.name) / "zielranges.json", server.PLAN
        try:
            server.PLAN = p
            self.assertEqual(self.call("/api/plan"), (200, {"charts": []}))
            C = [{"sit": "open", "me": "CO", "cells": " ".join(["r"] * 169)}]
            p.write_text(json.dumps(C), encoding="utf-8")
            self.assertEqual(self.call("/api/plan")[1]["charts"], C)
        finally:
            server.PLAN = old

    def test_fast_then_exact(self):
        """Schnellmodus: erst ein vorläufiges Ergebnis, dann die genaue Rechnung. Scheitert sie, bleibt das vorläufige."""
        from app.worker import Worker
        db = DB(os.path.join(TMP.name, "schnell.db"))
        w = Worker(db)
        try:
            db.set("fast", True)
            for text in (HU, AA):
                h, raw = parse_text(text)[0][0]
                db.add_hand(h, raw)
            get = lambda c: {r["id"][-1]: r[c] for r in db.q(f"select id,{c} from hands")}
            step = lambda: (lambda r: w.one(r["id"], unpack(r["data"]), bool(r["draft"])))(w.next()[0])
            step()
            step()
            self.assertEqual((get("status"), get("draft")), ({"1": 2, "2": 2}, {"1": 1, "2": 1}))
            self.assertEqual(db.q("select count(*) n from decisions")[0]["n"], 6)
            db.x("update hands set draft=0 where id like '%2'")
            orig, A.walk_postflop = A.walk_postflop, lambda *a: (_ for _ in ()).throw(A.EngineError("Test"))
            try:
                step()
            finally:
                A.walk_postflop = orig
            self.assertEqual((get("draft")["1"], db.q("select count(*) n from decisions")[0]["n"]), (0, 6))
            db.x("update hands set draft=1 where id like '%1'")
            step()
            self.assertEqual((get("status")["1"], get("draft")["1"], w.next()), (2, 0, []))
        finally:
            w.engine and w.engine.close()
            db.close()

    def test_study(self):
        q = dict(board=["Ks", "8h", "3d", "7c", "2d"], pot=10, stacks=[20, 20], pos=["BB", "BTN"], ranges=["22+, A2s+", "22+, ATo+"],
                 sizes={"flop": [50], "turn": [50], "river": [75], "raise": [50]}, line=[], donk=[True, True])
        self.assertEqual(self.call("/api/study", json.dumps(q))[0], 200)
        for _ in range(100):
            s = self.call("/api/study")[1]
            if s["status"] != "rechnet":
                break
            time.sleep(.2)
        self.assertEqual(s["status"], "fertig")
        self.assertLess(s["expl"], .5)
        n = self.call("/api/study/node", '{"path":[]}')[1]
        self.assertEqual(n["kind"], "act")
        self.assertGreaterEqual(self.call("/api/study/node", '{"path":[99]}')[0], 400)
        self.assertEqual(self.call("/api/study/node", '{"path":[]}')[0], 200)   # Solver lebt danach noch

    def test_bad_input(self):
        q = {"board": ["Ks", "Ks", "3d"], "pot": 10, "stacks": [20, 20], "pos": ["a", "b"], "ranges": ["AA", "KK"], "line": []}
        self.assertEqual(self.call("/api/study", json.dumps(q))[0], 400)
        self.assertEqual(self.call("/api/study", "kein json")[0], 400)
        self.assertEqual(self.call("/api/delete", "{}")[0], 400)
        self.assertEqual(self.call("/api/hand?id=gibtsnicht")[0], 400)
        self.assertEqual(self.call("/api/state", Host="boese.example")[0], 403)
        self.assertEqual(self.call("/api/resolve", "{}", Origin="http://boese.example")[0], 403)
        self.assertEqual(self.call("/%2e%2e/tables/realization.txt")[0], 404)


if __name__ == "__main__":
    unittest.main()
