"""Realisierungsfaktoren aus eigenen Postflop-Lösungen bestimmen.

Der Preflop-Solver braucht für jede Hand den Anteil am Pot, den sie nach dem Flop
wirklich gewinnt. Reine Equity reicht nicht, weil Position und Spielbarkeit zählen.
Hier werden typische Situationen auf zufälligen Flops gelöst und je Handklasse
EV / (Equity * Pot) gemessen. Ergebnis: tables/realization.txt (12 x 169 Werte).

Aufruf: python3 -m app.calibrate [Flops je Situation] [Durchläufe]
"""
from __future__ import annotations

import json
import random
import sys
import time

from .cards import CLASS, CLASS_COMBOS, DESC, card_str, expand, percent
from .engine import Engine
from .paths import TABLES, data_dir

RAKE = {"pct": 0.05, "cap": 10, "feeAt": 30, "fee": 1}
P6 = [{"stack": 100, "post": 2}, {"stack": 100, "post": 3}, {"stack": 100, "post": 4},
      {"stack": 100, "post": 5}, {"stack": 100, "contrib": .5, "post": 0},
      {"stack": 100, "contrib": 1, "post": 1}]
UTG, HJ, CO, BTN, SB, BB = range(6)
# Name, Aktionen (t je Spieler in Reihenfolge), Pottyp, OOP-Spieler, IP-Spieler, Angreifer
SPOTS = [
    ("BTN gegen BB", "fffbfc", 0, BB, BTN, BTN),
    ("UTG gegen BB", "bffffc", 0, BB, UTG, UTG),
    ("CO gegen BB", "ffbffc", 0, BB, CO, CO),
    ("SB gegen BB", "ffffbc", 0, SB, BB, SB),
    ("UTG gegen BTN", "bffcff", 0, UTG, BTN, UTG),
    ("3-Bet BB gegen BTN", "fffbfbc", 1, BB, BTN, BB),
    ("3-Bet SB gegen BTN", "fffbbfc", 1, SB, BTN, SB),
    ("3-Bet BTN gegen CO", "ffbbffc", 1, CO, BTN, BTN),
    ("4-Bet BTN gegen BB", "fffbfbbc", 2, BB, BTN, BTN),
    ("4-Bet CO gegen BTN", "ffbbffbc", 2, CO, BTN, CO),
]


def path_for(eng: Engine, acts: str) -> tuple[list[int], dict]:
    path: list[int] = []
    nd = eng.call("prenode", path=path)
    for t in acts:
        opts = [i for i, a in enumerate(nd["actions"]) if a["t"] == t or (t == "c" and a["t"] == "x")]
        path.append(opts[0])
        nd = eng.call("prenode", path=path, kappa=0.02, tau=0.1)
    return path, nd


def random_flop(rng: random.Random) -> list[str]:
    return [card_str(c) for c in rng.sample(range(52), 3)]


def feats(k: int) -> list[float]:
    r, c = divmod(k, 13)
    hi, lo = 12 - min(r, c), 12 - max(r, c)
    pair, su = r == c, c > r
    gap = hi - lo
    return [1, pair, su and not pair, pair * hi / 12, (not pair) * hi / 12, (not pair) * lo / 12,
            (not pair) * (gap == 1), (not pair) * (gap == 2), (not pair) * min(gap, 6) / 6,
            (not pair) * (hi == 12), su * lo / 12]


def ridge(X, y, w, lam=0.05):
    n = len(X[0])
    A = [[sum(wi * x[i] * x[j] for x, wi in zip(X, w)) + (lam if i == j else 0) for j in range(n)] for i in range(n)]
    b = [sum(wi * x[i] * yi for x, yi, wi in zip(X, y, w)) for i in range(n)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(A[r][i]))
        A[i], A[p], b[i], b[p] = A[p], A[i], b[p], b[i]
        for r in range(i + 1, n):
            f = A[r][i] / A[i][i]
            for c in range(i, n):
                A[r][c] -= f * A[i][c]
            b[r] -= f * b[i]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (b[i] - sum(A[i][j] * x[j] for j in range(i + 1, n))) / A[i][i]
    return x


def main(flops: int = 12, rounds: int = 2) -> None:
    eng = Engine()
    acc: dict = {}
    log = open(data_dir() / "calibration.log", "a", encoding="utf-8")

    def say(*a):
        print(*a, flush=True)
        print(*a, file=log, flush=True)

    for rnd in range(rounds):
        rng = random.Random(100 + rnd)
        base = dict(players=P6, rake=RAKE, iterations=250, target=.003, maxFlop=3)
        # Faktoren aus frueheren Runden zaehlen nur halb
        for v in acc.values():
            for a in v:
                for i in range(169):
                    a[i] *= 0.4
        for name, acts, typ, oop, ip, ag in SPOTS:
            eng.call("pre", **base)
            _, nd = path_for(eng, acts)
            pot = sum(nd["contrib"])
            stack = 100 - nd["contrib"][oop]
            net = pot - 0.05 * pot - (1 if pot >= 30 else 0)
            rng_cls = [nd["reach"][oop], nd["reach"][ip]]
            say(time.strftime("%H:%M:%S"), f"Runde {rnd + 1}", name, f"Pot {pot:.1f}",
                f"OOP {percent(rng_cls[0]):.1f}% IP {percent(rng_cls[1]):.1f}%")
            ranges = []
            for cl in rng_cls:
                m = max(cl)
                v = []
                for k in range(169):
                    x = cl[k] / m
                    r, c = divmod(k, 13)
                    plausible = c >= r or (12 - max(r, c)) + (12 - min(r, c)) >= 13 or min(r, c) == 0
                    v.append(x if x > 0.02 else (0.002 if plausible else 0.0))
                ranges.append(expand(v))
            for _ in range(flops):
                bd = random_flop(rng)
                bets = [.5] if typ < 2 else [.35]
                sz = [[{"bet": [] if (p == 0 and ag == ip and s == 0) else (bets if s == 0 else [.75]),
                        "raise": [.7] if s < 2 else [], "max": 2 if s < 2 else 1, "allin": 0.8}
                       for p in range(2)] for s in range(3)]
                for depth in (2, 1):
                    r = eng.call("post", board=bd, pot=pot, sizes=sz, rake=RAKE, iterations=60, check=60,
                                 target=.1, last=depth, mem=1300,
                                 players=[{"range": x, "stack": stack} for x in ranges],
                                 node={"path": [], "ev": False, "value": True})
                    if "toobig" not in r:
                        break
                for side, pl in enumerate(r["players"]):
                    key = (typ, side, int((oop, ip)[side] == ag))
                    ev, eq, w = acc.setdefault(key, [[0.0] * 169, [0.0] * 169, [0.0] * 169])
                    tmp: dict = {}
                    for i, v, e in zip(pl["combos"], pl["value"], pl["equity"]):
                        t = tmp.setdefault(CLASS[i], [0.0, 0.0, 0])
                        t[0] += v / net
                        t[1] += e
                        t[2] += 1
                    for k, (v, e, c) in tmp.items():
                        f = c / CLASS_COMBOS[k]
                        ev[k] += v / c * f
                        eq[k] += e / c * f
                        w[k] += f
                say("   ", " ".join(bd), f"{r['seconds']:.0f}s", f"{r['mem']:.0f}MB", f"expl {r['exploitability']:.2f}%",
                    "EV", [round(x, 2) for x in r["evs"]])
        # Tabelle schreiben: Regression ueber Handmerkmale plus gedaempfter Einzelwert
        out = []
        for typ in range(3):
            for ip in range(2):
                for ag in range(2):
                    v = acc.get((typ, ip, ag))
                    if not v:
                        raise SystemExit(f"keine Daten für {typ, ip, ag}")
                    ev, eq, w = v
                    ks = [k for k in range(169) if w[k] > 0 and eq[k] > 0]
                    y = [ev[k] / eq[k] for k in ks]
                    wt = [w[k] * CLASS_COMBOS[k] ** .5 for k in ks]
                    b = ridge([feats(k) for k in ks], y, wt)
                    pos = {k: i for i, k in enumerate(ks)}
                    row = []
                    for k in range(169):
                        fit = sum(p * q for p, q in zip(b, feats(k)))
                        if k in pos:
                            s = w[k] / (w[k] + 8)
                            fit = s * y[pos[k]] + (1 - s) * fit
                        row.append(min(1.8, max(0.15, fit)))
                    out.append(row)
                    say("Tabelle", typ, "IP" if ip else "OOP", "Angreifer" if ag else "Caller",
                        {n: round(row[DESC.index(n[0]) * 13 + DESC.index(n[1])] if n[0] == n[1] or n[2] == "s"
                                  else row[DESC.index(n[1]) * 13 + DESC.index(n[0])], 2)
                         for n in ("AA", "77", "22", "AKs", "A5s", "76s", "KTo", "T8o")})
        (TABLES / "realization.txt").write_text("\n".join(" ".join(f"{x:.4f}" for x in r) for r in out) + "\n", newline="\n")
        (TABLES / "realization.json").write_text(json.dumps({"runden": rnd + 1, "flops": flops, "stand": time.strftime("%Y-%m-%d %H:%M")}))
        eng.call("reload")
        eng.call("pre", **base)
        nd, line = None, []
        for i in range(5):
            nd = eng.call("prenode", path=[0] * i)
            line.append([(a["t"], a["to"], round(percent(s), 1)) for a, s in zip(nd["actions"], nd["strat"])])
        say("RFI", line)
    eng.close()
    say("FERTIG", time.strftime("%H:%M:%S"))


if __name__ == "__main__":
    main(*(int(x) for x in sys.argv[1:]))
