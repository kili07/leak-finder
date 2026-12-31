"""Spielt eine Hand nach und bewertet jede eigene Entscheidung mit dem Solver.

Ablauf: Preflop-Baum ab dem echten Zustand lösen, Range jedes Spielers nach jeder
Aktion fortschreiben, am Flop, Turn und River jeweils mit den echten Einsätzen und
Stacks neu lösen. EV-Verlust = EV der besten Aktion minus EV der gespielten.
Alle Größen in Big Blinds.
"""
from __future__ import annotations

import hashlib
import json
import math

from .cards import CLASS, CLASS_COMBOS, CLASS_NAMES, card, combo, expand
from .db import WRONG, best_of, judge
from .engine import Engine, EngineError
from .paths import TABLES

VERSION = 8
BUCKETS = [6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 65, 80, 100, 125, 150, 200, 300]
KAPPA_PRE, TAU_PRE = 0.03, 0.12
KAPPA_POST, KAPPA_HERO, TAU_POST = 0.03, 0.12, 0.03      # tau als Anteil vom Pot


def bucket(x: float) -> float:
    return min(BUCKETS, key=lambda b: abs(math.log(b / max(x, 1))))


def rake_for(h: dict, settings: dict) -> dict:
    if h["type"] == "tourney":
        return {"pct": 0, "cap": 0, "feeAt": 0, "fee": 0}
    s = settings.get("rake", {})
    return {"pct": s.get("pct", 5) / 100, "cap": s.get("cap", 0), "feeAt": s.get("feeAt", 30), "fee": s.get("fee", 1)}


class Solver:
    """Engine mit Ergebnisspeicher. `store` braucht get(key) und put(key, wert)."""

    def __init__(self, engine: Engine, store=None):
        self.e, self.store = engine, store
        self.loaded = None
        self.fast = False       # Schnellmodus: Preflop und Flop vereinfacht lösen
        self.rough = False      # seit dem Anlegen wurde mindestens einmal vereinfacht gelöst
        try:
            real = (TABLES / "realization.txt").read_bytes()
        except OSError:
            real = b""
        sha = hashlib.sha1(real).hexdigest()[:8]
        self.ver = f"{VERSION}:{sha}"
        if engine.real != sha:          # Tabelle wurde geändert, seit der Rechenkern läuft
            engine.call("reload")
            engine.real = sha

    def key(self, *a) -> str:
        return hashlib.sha1((self.ver + json.dumps(a, sort_keys=True)).encode()).hexdigest()

    def pre(self, req: dict, path: list[int], kappa: float = 0) -> dict:
        k = self.key("pre", req, path, kappa)
        if self.store is not None and (v := self.store.get(k)):
            return v
        rk = self.key("prereq", req)
        if self.loaded != rk:
            self.loaded = None
            self.e.call("pre", **req)
            self.loaded = rk
        v = self.e.call("prenode", path=path, kappa=kappa, tau=TAU_PRE)
        if self.store is not None:
            self.store.put(k, v)
        return v

    def post(self, configs: list[dict]) -> dict:
        """Nimmt die erste Baumgröße, die in den Speicher passt."""
        self.loaded = None
        if self.fast and len(configs[0]["board"]) == 3:
            configs, self.rough = quick(configs), True
        for i, c in enumerate(configs):
            r = self.e.call("post", **c)
            if "toobig" not in r:
                r["config"] = i
                return r
        raise EngineError("Spot ist zu groß für den Arbeitsspeicher")


# ------------------------------------------------------------------ Preflop

def table_state(h: dict) -> dict:
    """Spieler in Preflop-Reihenfolge, Einsätze und Aktionen in bb."""
    acted = {a["p"] for a in h["actions"]}
    ps = [p for p in h["players"] if p["name"] in acted or p["pos"] == "BB" or p["hero"]]
    posts = [a for a in h["actions"] if a["t"] == "post"]
    unit = max([h["bb"]] + [a["to"] for a in posts])
    rank = {"SB": 0, "BB": 1, "BTN": 99} if len(h["players"]) > 2 else {"BB": 0, "BTN": 1}
    order = {"UTG": 2, "UTG+1": 3, "UTG+2": 4, "UTG+3": 5, "UTG+4": 6, "UTG+5": 7, "LJ": 8, "HJ": 9, "CO": 10}
    ps.sort(key=lambda p: rank.get(p["pos"], order.get(p["pos"], 7)))
    post = {p["name"]: i for i, p in enumerate(ps)}
    first = next((a["p"] for a in h["actions"] if a["s"] == 0 and a["t"] in "fxcb"), None)
    if first in post:
        i = post[first]
        ps = ps[i:] + ps[:i]
    ante = {}
    for a in h["actions"]:
        if a["t"] == "ante":
            ante[a["p"]] = ante.get(a["p"], 0) + a["amt"] / unit
    con = {a["p"]: a["to"] / unit for a in posts}
    return {
        "unit": unit, "names": [p["name"] for p in ps], "pos": [p["pos"] for p in ps],
        "post": [post[p["name"]] for p in ps],
        "stack": [p["stack"] / unit - ante.get(p["name"], 0) for p in ps],
        "contrib": [con.get(p["name"], 0.0) for p in ps],
        "folded": [False] * len(ps), "vol": [False] * len(ps),
        "range": [[1.0] * 169 for _ in ps], "dead": sum(ante.values()),
        "cur": max([1.0] + list(con.values())), "lastRaise": 1.0, "raises": 0, "aggr": -1,
        "toAct": 0, "nTo": len(ps), "hero": next(i for i, p in enumerate(ps) if p["hero"]),
        "cards": {p["name"]: p["cards"] for p in ps},
    }


def rake_of(rake: dict, pot: float, preflop: bool = False) -> float:
    if preflop and pot < 8:
        return 0.0
    x = pot * rake["pct"]
    x = min(x, rake["cap"]) if rake.get("cap") else x
    return x + (rake.get("fee", 0) if rake.get("feeAt") and pot >= rake["feeAt"] else 0)


def pre_request(S: dict, eff: float, rake: dict, line: list, exact: bool, need: dict | None = None) -> dict:
    """exact: echte Stacks, sonst auf Stufen gerundet, damit sich Lösungen wiederverwenden lassen."""
    n = len(S["names"])
    pl = []
    for i in range(n):
        st = min(S["stack"][i] if exact or S["vol"][i] else bucket(S["stack"][i]), eff)
        st = max(st, S["contrib"][i], (need or {}).get(i, 0))
        d = {"stack": round(st, 4), "contrib": round(S["contrib"][i], 4), "post": S["post"][i]}
        if S["folded"][i]:
            d["folded"] = True
        if S["vol"][i]:
            d["vol"] = True
        if any(x != 1.0 for x in S["range"][i]):
            d["range"] = [round(x, 4) for x in S["range"][i]]
        pl.append(d)
    r = dict(players=pl, dead=round(S["dead"], 4), cur=round(S["cur"], 4), lastRaise=round(S["lastRaise"], 4),
             toAct=S["toAct"], nTo=S["nTo"], raises=S["raises"], aggr=S["aggr"], rake=rake,
             rakePreflopFrom=8, iterations=250, target=.004, maxFlop=3 if n > 3 else 4, line=line)
    vol = sum(1 for i in range(n) if S["vol"][i] and not S["folded"][i])
    if vol:
        r.update(iterations=150, target=.012, maxFlop=4 if vol + S["nTo"] <= 5 or S["raises"] else 3)
    if n > 6:
        r["maxFlop"] = max(2 if n > 7 else 3, min(4, vol + 1))
        r["iterations"] = 120
        r["seconds"] = 60
    return r


def quick_pre(r: dict, eff: float, need: dict | None = None) -> dict:
    """Schnellmodus preflop: weniger Durchläufe, und wer noch nicht dabei ist, hat den wirksamen Stack. So passen mehr
    gespeicherte Lösungen. Gemessen am 2026-12-30 an 279 Händen: 45 von 46 Fehlern gefunden, 2 falsche bei 301 Entscheidungen.
    """
    pl = [p if p.get("vol") else {**p, "stack": round(max(eff, p["contrib"], (need or {}).get(i, 0)), 4)} for i, p in enumerate(r["players"])]
    return {**r, "players": pl, "iterations": min(100, r["iterations"]), "target": max(.02, r["target"])}


def eff_stack(S: dict, i: int) -> float:
    others = [j for j in range(len(S["names"])) if j != i and not S["folded"][j]]
    vol = [j for j in others if S["vol"][j]]
    return min(S["stack"][i], max(S["stack"][j] for j in (vol or others)))


def match(node: dict, t: str, to: float, allin: bool) -> int | None:
    best, bd = None, 0.13
    for i, a in enumerate(node["actions"]):
        if t != "b":
            if a["t"] == t or (t == "c" and a["t"] == "x") or (t == "x" and a["t"] == "c" and a["to"] == to):
                return i
        elif a["t"] == "b":
            d = abs(math.log(a["to"] / to))
            if allin and i == len(node["actions"]) - 1 and d < 0.3:
                d = 0.0
            if d < bd:
                best, bd = i, d
    return best


def spot_pre(S: dict, i: int) -> str:
    vol = [j for j in range(len(S["names"])) if S["vol"][j] and not S["folded"][j] and j != i]
    if S["raises"] == 0:
        return "limped" if S["cur"] <= S["contrib"][i] + 1e-9 else "iso" if vol else "rfi"
    if S["raises"] == 1:
        if S["vol"][i]:
            return "limp_raise"
        return "squeeze" if len(vol) > 1 else "vs_open"
    if S["raises"] == 2:
        return "vs_3bet" if S["vol"][i] else "cold_3bet"
    return "vs_4bet"


def walk_preflop(h: dict, sv: Solver, rake: dict) -> tuple[dict, list[dict]]:
    S = table_state(h)
    hero = S["hero"]
    out: list[dict] = []
    f, rake = S["unit"] / h["bb"], rake_unit(rake, S["unit"] / h["bb"])
    hk = CLASS[combo(*(card(c) for c in S["cards"][S["names"][hero]]))]
    cur, cur_exact = None, False  # (Anfrage, Pfad, Stackgröße)

    def request(want, line, exact, need):
        r = pre_request(S, want, rake, line, exact, need)
        if sv.fast:
            sv.rough = True
            r = quick_pre(r, want, need)
        return r

    acts = [a for a in h["actions"] if a["s"] == 0 and a["t"] in "fxcb" and a["p"] in S["names"]]
    last_hero = max((k for k, a in enumerate(acts) if a["p"] == h["hero"]), default=-1)
    went_flop = bool(h["board"])
    for k, a in enumerate(acts):
        if k > last_hero and not went_flop:
            break
        p = S["names"].index(a["p"])
        to = a["to"] / S["unit"]
        exact = S["raises"] > 0
        e = eff_stack(S, hero if not S["folded"][hero] else p)
        want = max(2.0, round(e / 5) * 5 if e > 50 else round(e / 2.5) * 2.5 if e > 12 else round(e * 2) / 2) if exact else bucket(e)
        if any(S["vol"][j] and S["contrib"][j] >= S["stack"][j] - 1e-6 for j in range(len(S["names"]))) or a.get("allin"):
            want, exact = e, True
        if a["t"] == "b":
            want = max(want, min(to, S["stack"][p]))
        want = round(max(want, S["cur"]), 4)
        need = {p: min(to, S["stack"][p])} if a["t"] == "b" else None
        ln = [{"t": a["t"], "to": round(to, 3)}]
        if a["t"] == "b" and not a.get("allin"):
            ln[0]["to"] = max(round(to * 4) / 4, S["cur"] + .25)
        if cur and (abs(math.log(cur[2] / want)) > 0.13 or (a.get("allin") and not cur_exact)):
            cur = None
        node = None
        if cur:
            node = sv.pre(cur[0], cur[1])
            if node.get("player") != p or match(node, a["t"], to, a.get("allin", False)) is None:
                cur = None
        if not cur:
            if S["toAct"] != p:
                raise EngineError(f"Preflop-Reihenfolge passt nicht ({a['p']})")
            vol = [j for j in range(len(S["names"])) if S["vol"][j] and not S["folded"][j]]
            cur_exact = exact
            # Aktionen, die der Grundbaum nicht kennt, gleich mitgeben
            odd = a["t"] == "b" or (a["t"] == "c" and ((S["raises"] == 0 and not vol and S["contrib"][p] == 0)
                                    or (S["raises"] >= 2 and p not in vol) or (S["raises"] == 1 and len(vol) > 1)))
            cur = (request(want, ln if odd else [], exact, need), [], want)
            node = sv.pre(cur[0], [])
            if node.get("player") != p:
                raise EngineError(f"Preflop-Reihenfolge passt nicht ({a['p']})")
            if match(node, a["t"], to, a.get("allin", False)) is None:
                cur = (request(want, ln, exact, need), [], want)
                node = sv.pre(cur[0], [])
        ix = match(node, a["t"], to, a.get("allin", False))
        if ix is None:
            c = [i for i, x in enumerate(node["actions"]) if x["t"] == a["t"]]
            if not c:
                raise EngineError(f"Preflop-Aktion nicht im Baum: {a['t']} {to:.2f}")
            ix = c[-1]
        pot = S["dead"] + sum(min(c, S["stack"][p]) for c in S["contrib"])     # mehr kann man nicht gewinnen
        if p == hero:
            st, ev = [s[hk] for s in node["strat"]], [v[hk] for v in node["ev"]]
            w = node["reach"][p]
            tot = sum(x * n for x, n in zip(w, CLASS_COMBOS)) or 1
            opp = [j for j in range(len(S["names"])) if j != hero and not S["folded"][j] and S["vol"][j]]
            call = max(0.0, min(S["cur"], S["stack"][p]) - S["contrib"][p])
            out.append(dict(
                street=0, mine=S["contrib"][p], rake=rake_of(rake, pot + call, True), spot=spot_pre(S, hero), pos=S["pos"][hero],
                vs=S["pos"][S["aggr"]] if S["raises"] else (S["pos"][opp[0]] if opp else ""),
                pot=pot, call=call, behind=S["stack"][p] - S["contrib"][p],
                eff=e, action=ix, played={"t": a["t"], "to": to}, order=h["actions"].index(a),
                detail=dict(kind="pre", actions=[{"t": x["t"], "to": x["to"], "freq": f, "ev": v,
                                                 "range": sum(s[c] * w[c] * CLASS_COMBOS[c] for c in range(169)) / tot}
                                                for x, f, v, s in zip(node["actions"], st, ev, node["strat"])],
                            cls=hk, reach=rnd(w), strat=[rnd(s) for s in node["strat"]], ev=[rnd(v) for v in node["ev"]],
                            opp=[{"pos": S["pos"][j], "reach": rnd(norm(S["range"][j]))} for j in opp]),
            ))
        # Range des Handelnden fortschreiben
        after = sv.pre(cur[0], cur[1] + [ix], KAPPA_PRE)["reach"][p]
        before = node["reach"][p]
        mass = lambda r: sum(x * n for x, n in zip(r, CLASS_COMBOS))
        freq = mass(after) / max(mass(before), 1e-12)
        if a["t"] == "c":
            after = population(S, p, node, ix, before, after, freq)
        S["range"][p] = norm(after)
        if p == hero:
            S["range"][p][hk] = max(S["range"][p][hk], .02)
        exact_size = a["t"] != "b" or abs(math.log(node["actions"][ix]["to"] / to)) < 0.13
        if a["t"] == "f":
            S["folded"][p] = True
            if p == hero:
                break
        elif a["t"] in "cb":
            S["contrib"][p] = to
            S["vol"][p] = True
            if a["t"] == "b" and to > S["cur"] + 1e-9:
                S["lastRaise"] = max(1.0, to - S["cur"])
                S["cur"] = to
                S["raises"] += 1
                S["aggr"] = p
                S["nTo"] = len(S["names"])
        n, q = len(S["names"]), (p + 1) % len(S["names"])
        S["nTo"] -= 1
        while S["nTo"] > 0 and (S["folded"][q] or S["stack"][q] - S["contrib"][q] < 1e-9):
            q, S["nTo"] = (q + 1) % n, S["nTo"] - 1      # ausgestiegene Plätze überspringen
        S["toAct"] = q
        cur = (cur[0], cur[1] + [ix], cur[2]) if freq > (.15 if a["t"] == "c" else .02) and exact_size else None
    return S, [rescale(d, f) for d in out]


def rake_unit(rake: dict, f: float) -> dict:
    """Rake-Grenzen sind in Big Blinds angegeben, gerechnet wird in der größten Blind (Straddle)."""
    return rake if f == 1 else {**rake, **{k: rake.get(k, 0) / f for k in ("cap", "feeAt", "fee")}}


def rescale(d: dict, f: float) -> dict:
    """Ergebnis von Rechen-Einheiten (Straddle) in Big Blinds umrechnen."""
    if f == 1:
        return d
    for k in ("pot", "call", "behind", "eff", "mine", "rake"):
        d[k] *= f
    d["played"]["to"] *= f
    x = d["detail"]
    for a in x["actions"]:
        a["to"] *= f
        a["ev"] *= f
    x["ev"] = [[v * f for v in r] for r in x["ev"]]
    if s := x.get("start"):
        s["pot"] *= f
        s["stacks"] = [v * f for v in s["stacks"]]
        s["line"] = [{**a, "to": a["to"] * f} for a in s["line"]]
        for q in s.get("pots") or []:
            q["amt"] *= f
    return d


def side_pots(total: dict, live: list[str], dead: float) -> list[dict] | None:
    """Haupt- und Nebenpots vor einer Straße, wenn jemand mit weniger all-in ist."""
    lv = sorted({round(total[n], 4) for n in live})
    if len(live) < 3 or lv[-1] - lv[0] < .01:
        return None
    out, prev = [], 0.0
    for i, x in enumerate(lv):
        top = 1e18 if i == len(lv) - 1 else x
        amt = sum(max(0.0, min(t, top) - prev) for t in total.values()) + (dead if i == 0 else 0)
        out.append({"amt": round(amt, 4), "in": [j for j, n in enumerate(live) if total[n] >= x - .001]})
        prev = x
    return out


PREMIUM = {CLASS_NAMES.index(n) for n in ("AA", "KK", "QQ", "JJ", "TT", "AKs", "AKo", "AQs")}


def population(S: dict, p: int, node: dict, ix: int, before, after, freq: float) -> list[float]:
    """Limps und Kaltcalls, die der Solver fast nie spielt, kommen in echt oft vor.

    Dann gilt statt der Solver-Range eine angenommene: die Hände mit dem höchsten
    EV für diese Aktion, Premiumhände selten, weil sie meistens erhöht werden.
    """
    vol = [j for j in range(len(S["names"])) if S["vol"][j] and not S["folded"][j] and j != p]
    if S["raises"] == 0:
        share = .30
    elif S["raises"] == 1:
        share = .30 if S["pos"][p] == "BB" else .15
        if S["vol"][p]:
            share = .6
    else:
        share = .5 if S["vol"][p] else .06
    base = sum(x * n for x, n in zip(before, CLASS_COMBOS))
    if freq >= share / 2:
        return after
    ev = node["ev"][ix]
    out, got = [0.0] * 169, 0.0
    for k in sorted(range(169), key=lambda k: -ev[k]):
        if got >= share * base:
            break
        f = .25 if k in PREMIUM and S["raises"] < 2 else 1.0
        out[k] = before[k] * f
        got += out[k] * CLASS_COMBOS[k]
    return [max(a, b) for a, b in zip(out, after)]


def norm(r: list[float]) -> list[float]:
    m = max(r) or 1
    return [x / m if x / m > 1e-4 else 0.0 for x in r]


def rnd(v, d: int = 3) -> list[float]:
    return [round(x, d) for x in v]


# ------------------------------------------------------------------ Postflop

def sizes(np_: int, street: int, level: int, donk: list[bool], spr: float) -> list:
    """Einsatzgrößen je Straße und Spieler. level 0 ist der feinste Baum."""
    S = lambda bet, rai, mx, ai=0.0: {"bet": bet, "raise": rai, "max": mx, "allin": ai}
    if np_ > 2:
        first = {0: S([.5], [.5], 2, .6), 1: S([.6], [.6], 2, .8), 2: S([.33, .75], [.6], 2, 1.0)}
        later = {1: S([.6], [], 1), 2: S([.7], [], 1, .7)}
    elif street == 0:
        first = {0: S([[.33, .75], [.5], [.5]][level], [.5], 2, .5)}
        later = {1: S([.75], [.5], 2 if level < 2 else 1, .8), 2: S([.75], [], 1, .8)}
    elif street == 1:
        first = {1: S([.33, .75, 1.25] if level == 0 else [.6], [.5], 3 if level == 0 else 2, 1.0)}
        later = {2: S([.5, 1.0], [.6], 2, 1.0)}
    else:
        first, later = {2: S([.25, .5, .75, 1.25], [.5, 1.0], 3, 2.5)}, {}
    out = []
    for s in range(3):
        row = []
        for p in range(np_):
            z = dict((first if s == street else later).get(s, S([], [], 1)))
            if s == street and not donk[p]:
                z["bet"] = []
                z["allin"] = 0.0 if spr > 1 else z["allin"]
            row.append(z)
        out.append(row)
    return out


def post_configs(board, pot, stacks, ranges, line, donk, rake, budget: float = 1.0, pots=None, mid=None) -> list[dict]:
    n, st = len(stacks), len(board) - 3
    spr = min(sorted(stacks)[-2:]) / pot
    cfg = []
    for level in ((0, 1, 2) if n == 2 else (0,)):
        last = 2 if n == 2 or st > 0 else (1 if n == 3 else 0)
        it, tgt, sec = [(120, .5, 70), (240, .3, 30), (800, .1, 10)][st]
        if n > 2:
            it, tgt, sec = [(120, .8, 60), (160, .6, 45), (500, .3, 15)][st]
        cfg.append(dict(board=board, pot=round(pot, 4), rake=rake, line=line, last=last, iterations=it, check=40 if st < 2 else 100,
                        target=tgt, seconds=sec * budget, mem=1100, sizes=sizes(n, st, level, donk, spr),
                        players=[{"stack": round(s, 4), "range": r} for s, r in zip(stacks, ranges)]))
    if mid:
        # Eigene Entscheidung gegen einen Einsatz: Raise anbieten, und der Gegner darf darauf noch All-in gehen
        for c in cfg:
            c["mid"] = mid
            for z in c["sizes"][st]:
                z["raise"] = z["raise"] or [.6]
                z["max"] = max(z["max"], mid["raises"] + 2)
    if pots:
        for c in cfg:
            c.update(pots=pots, pot=round(sum(q["amt"] for q in pots), 4))
    # letzter Ausweg: letzte Straße ohne Einsätze
    c = dict(cfg[-1])
    c["last"] = st if n > 2 else min(st + 1, 2)
    cfg.append(c)
    return cfg


def quick(cfg: list[dict]) -> list[dict]:
    """Schnellmodus am Flop: kleinster Baum, eine Straße weniger mit Einsätzen, früher fertig.

    Turn und River werden weiter ganz gelöst, sobald die Hand dort ankommt. Gemessen am 2026-12-30 an 84 Händen gegen die
    genaue Rechnung: zu zweit 14 von 16 Fehlern gefunden und 9 falsche bei 119 Entscheidungen, mit mehr Spielern 6 von 10
    und 7 falsche bei 48.
    """
    two = len(cfg[0]["players"]) == 2
    out = []
    for c in cfg[2:] if two else cfg:
        c = {**c, "check": 10, "target": 1.0 if two else 1.6, "last": max(0, c["last"] - 1)}
        out.append(c)
    return out


def prune(r: list[float], keep: int | None, limit: float = .01) -> list[float]:
    m = max(r) or 1
    r = [x / m if x / m >= limit else 0.0 for x in r]
    if keep is not None:
        # eigene Hand samt gleichwertiger Farben, damit die Farbsymmetrie erhalten bleibt
        r[keep] = max(r[keep], .02)
    return [round(x, 4) for x in r]


def full(q: dict) -> list[float]:
    r = [0.0] * 1326
    for c, w in zip(q["combos"], q["reach"]):
        r[c] = w
    return r


def spot_post(street: int, facing: bool, bet_before: bool, prev_aggr, hero: str, ip: bool) -> str:
    if facing:
        return "vs_raise" if bet_before else "vs_bet"
    if prev_aggr == hero:
        return "cbet" if street == 1 else "barrel"
    if ip:
        return "stab"
    return "lead"


def walk_postflop(h: dict, S: dict, sv: Solver, rake: dict, progress=None) -> tuple[list[dict], str | None]:
    unit, board = S["unit"], h["board"]
    heron = h["hero"]
    act = [i for i in sorted(range(len(S["names"])), key=lambda i: S["post"][i]) if not S["folded"][i]]
    names = [S["names"][i] for i in act]
    pos = dict(zip(S["names"], S["pos"]))
    if len(board) < 3 or heron not in names or len(names) < 2:
        return [], None
    if len(names) > 4:
        return [], "Mehr als vier Spieler am Flop: nicht berechnet"
    left = {n: S["stack"][i] - S["contrib"][i] for n, i in zip(names, act)}
    f, tourney, rake = unit / h["bb"], h["type"] == "tourney", rake_unit(rake, unit / h["bb"])
    total = dict(zip(S["names"], S["contrib"]))       # bisher eingesetzt, auch von Ausgestiegenen
    pot = S["dead"] + sum(S["contrib"])
    ranges = {n: expand(S["range"][i]) for n, i in zip(names, act)}
    prev = S["names"][S["aggr"]] if S["aggr"] >= 0 else None
    hc = [card(c) for c in S["cards"][heron]]
    hcomb = combo(*hc)
    out: list[dict] = []
    for st in range(1, 4):
        if len(board) < st + 2:
            break
        acts = [a for a in h["actions"] if a["s"] == st and a["t"] in "fxcb"]
        rest = [a for a in h["actions"] if a["s"] >= st and a["p"] == heron and a["t"] in "fxcb"]
        if not acts or not rest:
            break
        bd = board[:st + 2]
        # Karten des Boards aus den Ranges nehmen, dann ausduennen
        dead = {card(c) for c in bd}
        rr = []
        for n in names:
            r = ranges[n]
            r = [0.0 if (a in dead or b in dead) else w for w, (a, b) in zip(r, _pairs())]
            if n == heron and r[hcomb] <= 0:
                r[hcomb] = .02
            rr.append(prune(r, hcomb if n == heron else None))
        line = [{"t": a["t"], "to": round(a["to"] / unit, 4), "opp": a["p"] != heron} for a in acts]
        n_ = len(names)
        # Vor dem ersten Einsatz der Vorstreet-Aggressor: Anspielen nur, wo es ueblich ist
        ag = names.index(prev) if prev in names else -1
        donk = [st > 1 or ag < 0 or i >= ag for i in range(n_)]
        if n_ == 2 and st == 1 and ag == 1:
            donk[0] = False
        if progress:
            progress(["Flop", "Turn", "River"][st - 1])
        pots = side_pots(total, names, S["dead"])
        r = sv.post(post_configs(bd, pot, [left[n] for n in names], rr, line, donk, rake, pots=pots))
        # Ausgangslage der Straße, damit der Spot später im Solver geöffnet werden kann
        start = dict(board=bd, pot=round(pot, 3), pos=[pos[n] for n in names], stacks=[round(left[n], 3) for n in names],
                     ranges=[rnd(x) for x in rr], line=line, hero=names.index(heron), donk=donk, rake=not tourney, pots=pots)
        path: list[int] = []
        com = {n: 0.0 for n in names}
        folded: set[str] = set()
        curbet, bets, street_aggr, last_raise = 0.0, 0, None, 0.0
        kap = dict(kappa=[KAPPA_HERO if n == heron else KAPPA_POST for n in names], tau=TAU_POST * pot)
        stop = False
        for k, a in enumerate(acts):
            me = a["p"] == heron
            if me and curbet > com[heron] + 1e-9:
                # Gegen einen Einsatz ab hier neu lösen, mit den Ranges, die zu den echten Aktionen passen.
                # Sonst stammt die Strategie aus Durchläufen, in denen diese Linie kaum vorkam.
                end = sv.e.call("postnode", path=path, ev=False, equity=False, **kap)
                rr = [prune(full(q), hcomb if n == heron else None) for n, q in zip(names, end["players"])]
                hi = names.index(heron)
                mid = dict(com=[round(com[n], 4) for n in names], folded=[i for i, n in enumerate(names) if n in folded],
                           toAct=hi, nTo=(names.index(street_aggr) - hi) % n_, raises=bets, cur=round(curbet, 4),
                           lastRaise=round(last_raise, 4))
                r = sv.post(post_configs(bd, pot, [left[n] for n in names], rr, line[k:], donk, rake, pots=pots, mid=mid))
                path = []
            node = sv.e.call("postnode", path=path, ev=me, br=True, equity=me, **kap)
            if node["kind"] != "act" or names[node["player"]] != a["p"]:
                raise EngineError(f"Postflop-Reihenfolge passt nicht ({a['p']})")
            to = a["to"] / unit
            ix = None
            if a["t"] == "b":
                c = [i for i, x in enumerate(node["actions"]) if x["t"] == "b"]
                ix = min(c, key=lambda i: abs(math.log(node["actions"][i]["to"] / to))) if c else None
            else:
                ix = next((i for i, x in enumerate(node["actions"]) if x["t"] == a["t"]), None)
            if ix is None:
                raise EngineError(f"Aktion nicht im Baum: {a['t']} {to:.2f}")
            if me:
                out.append(post_decision(node, ix, a, names, pos, hcomb, st, spot_post(
                    st, curbet > com[heron] + 1e-9, street_aggr == heron or (bets > 1 and com[heron] > 0), prev, heron,
                    names[-1] == heron), bd, left[heron] - com[heron], h, to, folded, curbet, com[heron],
                    dict(tree=r["config"], expl=r["exploitability"], iterations=r["iterations"], seconds=round(r["seconds"], 1),
                         players=n_, path=list(path))))
                x = out[-1]
                x["rake"] = rake_of(rake, x["pot"] + x["call"])
                if start:
                    x["detail"]["start"], start = start, None
            path.append(ix)
            if a["t"] == "f":
                folded.add(a["p"])
                if me:
                    stop = True
                    break
            else:
                com[a["p"]] = to
                if a["t"] == "b":
                    last_raise = to - curbet
                    curbet = to
                    bets += 1
                    street_aggr = a["p"]
        if stop or not [a for a in h["actions"] if a["s"] > st and a["p"] == heron and a["t"] in "fxcb"]:
            break
        end = sv.e.call("postnode", path=path, ev=False, equity=False, **kap)
        for i, n in enumerate(names):
            ranges[n] = full(end["players"][i])
            left[n] = max(0.0, left[n] - com[n])
            total[n] += com[n]
        pot += sum(com.values())
        names = [n for n in names if n not in folded]
        prev = street_aggr if street_aggr in names else (None if street_aggr is None else prev)
        if len(names) < 2:
            break
    return [rescale(d, f) for d in out], None


_P = None


def _pairs():
    global _P
    if _P is None:
        from .cards import COMBOS
        _P = COMBOS
    return _P


def post_decision(node, ix, a, names, pos, hcomb, st, spot, bd, behind, h, to, folded, curbet, mine, meta) -> dict:
    pl = node["players"][node["player"]]
    if hcomb not in pl["combos"]:
        raise EngineError("Eigene Hand fehlt in der Range")
    hi = pl["combos"].index(hcomb)
    tot = sum(pl["reach"]) or 1
    acts = [{"t": x["t"], "to": x["to"], "freq": s[hi], "ev": v[hi],
             "range": sum(p * q for p, q in zip(s, pl["reach"])) / tot}
            for x, s, v in zip(node["actions"], node["strat"], node["ev"])]
    call = max(0.0, min(curbet - mine, behind))
    opp = []
    for i, n in enumerate(names):
        if i == node["player"] or n in folded:
            continue
        q = node["players"][i]
        m = max(q["reach"]) or 1
        t = sum(q["reach"]) or 1
        opp.append({"pos": pos[n], "combos": q["combos"], "reach": rnd([x / m for x in q["reach"]]),
                    "eq": sum(x * e for x, e in zip(q["reach"], q["equity"])) / t})
    m = max(pl["reach"]) or 1
    # Einsätze über den eigenen Stack hinaus kann man nicht gewinnen
    pot = node["pot"] - sum(max(0.0, c - mine - behind) for c in node["streetContrib"])
    return dict(street=st, mine=mine, spot=spot, pos=pos[names[node["player"]]],
                vs=opp[0]["pos"] if len(opp) == 1 else "mehrere", pot=pot, call=call, behind=behind,
                eff=min(behind, 1e9), action=ix, played={"t": a["t"], "to": to}, order=h["actions"].index(a),
                detail=dict(kind="post", board=bd, actions=acts, combo=hcomb, equity=pl["equity"][hi],
                            rangeEq=sum(x * e for x, e in zip(pl["reach"], pl["equity"])) / tot,
                            combos=pl["combos"], reach=rnd([x / m for x in pl["reach"]]), strat=[rnd(s) for s in node["strat"]],
                            ev=[rnd(v, 2) for v in node["ev"]], eq=rnd(pl["equity"], 2), opp=opp, meta=meta))


# ------------------------------------------------------------------ Bewertung

GRADES = ["beste", "gut", "ungenau", "fehler", "grob"]


def grade(d: dict) -> None:
    """Setzt loss, freq und grade. Rauschen der Lösung und knappe Entscheidungen (judge) zählen nicht als Fehler."""
    A = d["detail"]["actions"]
    best = best_of(d)
    loss = max(0.0, A[best]["ev"] - A[d["action"]]["ev"])
    freq = A[d["action"]]["freq"]
    ref = max(d["pot"], 5.0)
    noise = 0.02 if d["street"] == 0 else max(.004, d["detail"]["meta"]["expl"] / 100 * .6) * d["pot"]
    steps = (.01, .03, .08) if d["street"] else (.012, .03, .10)
    if loss <= noise or judge(d, d["action"])[2] != WRONG:
        g = 0 if freq >= .35 or loss <= noise / 2 else 1
        loss = 0.0
    else:
        x = loss / ref
        g = 1 if x < steps[0] else 2 if x < steps[1] else 3 if x < steps[2] else 4
    d.update(loss=loss, freq=freq, grade=g, best=best)


def allin_ev(h: dict, engine: Engine) -> float | None:
    """Ergebnis, wenn man beim All-in genau seinen Equity-Anteil bekäme (in Cent)."""
    folded = {a["p"] for a in h["actions"] if a["t"] == "f"}
    live = [p for p in h["players"] if p["name"] not in folded and p["inv"] > 0]
    hero = next(p for p in h["players"] if p["hero"])
    if hero["name"] in folded or len(live) < 2 or any(not p["cards"] for p in live):
        return None
    st = max((a["s"] for a in h["actions"] if a["t"] in "xcb"), default=0)
    n = [0, 3, 4, 5][st]
    if n == 5 or len(h["board"]) < 5:
        return None
    if sum(1 for p in live if p["stack"] - p["inv"] > 0) > 1:
        return None
    fees = sum(h["fees"].values())
    keep = 1 - fees / h["pot"]
    total, prev = 0.0, 0
    for lv in sorted({p["inv"] for p in live}):
        el = [p for p in live if p["inv"] >= lv]
        amt = sum(min(p["inv"], lv) - min(p["inv"], prev) for p in h["players"])
        if lv == max(p["inv"] for p in live):
            amt += sum(max(0, p["inv"] - lv) for p in h["players"])
        prev = lv
        if hero not in el:
            continue
        if len(el) == 1:
            total += amt
            continue
        dead = [c for p in live if p not in el for c in p["cards"]]
        eq = engine.call("equity", hands=[p["cards"] for p in el], board=h["board"][:n], dead=dead)["equity"]
        total += amt * keep * eq[el.index(hero)]
    return total - hero["inv"]
