"""Auswertung über viele Hände: Kennzahlen, Leaks, Verläufe. Beträge in bb."""
from __future__ import annotations

import math

from .db import DB, fragile

STREET = ["Preflop", "Flop", "Turn", "River"]
SPOT = {
    "rfi": "Als Erster im Pot", "iso": "Gegen Limper", "limped": "Big Blind im gelimpten Pot", "vs_open": "Gegen ein Open",
    "squeeze": "Gegen Open und Call", "limp_raise": "Eigener Limp, dann Raise", "vs_3bet": "Gegen eine 3-Bet",
    "cold_3bet": "Kalt gegen eine 3-Bet", "vs_4bet": "Gegen eine 4-Bet",
    "cbet": "C-Bet", "barrel": "Weiterbarreln", "stab": "Bet nach Check des Gegners", "lead": "Ohne Initiative zuerst dran",
    "vs_bet": "Gegen eine Bet", "vs_raise": "Gegen ein Raise",
}
POS = ["UTG", "UTG+1", "UTG+2", "LJ", "HJ", "CO", "BTN", "SB", "BB"]


def spot_title(street: int, spot: str, pos: str = "") -> str:
    if street == 0:
        if spot == "vs_open" and pos == "BB":
            return "Big Blind verteidigen"
        return SPOT.get(spot, spot)
    return f"{SPOT.get(spot, spot)} ({STREET[street]})"


def where(f: dict) -> tuple[str, list]:
    w, a = ["1=1"], []
    if f.get("stake"):
        t, bb = f["stake"].split(":")
        w += ["h.type=?", "h.bb=?"]
        a += [t, int(bb)]
    if f.get("from"):
        w.append("h.ts>=?")
        a.append(f["from"])
    if f.get("to"):
        w.append("h.ts<=?")
        a.append(f["to"] + " 99")
    return " and ".join(w), a


def _tendency(diffs: list[list[float]]) -> dict:
    """Welche Aktion zu oft (over) und zu selten (under) vorkommt. t: Unterschied im Verhältnis zu seiner Streuung
    von Fall zu Fall. Ab etwa 2 bleibt er wahrscheinlich auch bei neuen Händen bestehen."""
    n = len(diffs)
    m = [sum(d[i] for d in diffs) / n for i in range(3)]
    over, under = max(range(3), key=lambda i: m[i]), min(range(3), key=lambda i: m[i])
    top = over if m[over] >= -m[under] else under
    var = (sum((d[top] - m[top]) ** 2 for d in diffs) + .25) / n
    return {"act": "fcb"[top], "diff": m[top], "t": m[top] / math.sqrt(var / n), "over": "fcb"[over], "under": "fcb"[under],
            "overBy": m[over], "underBy": -m[under]}


def leaks(db: DB, f: dict) -> list[dict]:
    w, a = where(f)
    rows = db.q(f"select d.* from (select hand,idx,street,spot,pos,action,loss,grade,gf,gc,gb,multi,pot from decisions) d "
                f"join hands h on h.id=d.hand where {w} and h.status=2", *a)
    g: dict = {}
    for r in rows:
        key = (r["street"], r["spot"], "BB" if r["spot"] == "vs_open" and r["pos"] == "BB" else "")
        x = g.setdefault(key, dict(n=0, loss=0.0, bad=0, hero=[0, 0, 0], gto=[0.0, 0.0, 0.0], d=[], top=[], byact={}))
        x["n"] += 1
        x["loss"] += r["loss"]
        x["bad"] += r["grade"] >= 2
        i = {"f": 0, "x": 1, "c": 1, "b": 2}[r["action"]]
        x["hero"][i] += 1
        for j, p in enumerate((r["gf"], r["gc"], r["gb"])):
            x["gto"][j] += p
        x["d"].append([(j == i) - p for j, p in enumerate((r["gf"], r["gc"], r["gb"]))])
        x["byact"]["fcb"[i]] = x["byact"].get("fcb"[i], 0) + r["loss"]
        x["top"].append((r["loss"], r["hand"], r["idx"]))
    out = []
    for (street, spot, pos), x in g.items():
        n = x["n"]
        x["top"].sort(reverse=True)
        out.append(dict(street=street, spot=spot, pos=pos, title=spot_title(street, spot, pos), n=n, loss=x["loss"], per=x["loss"] / n,
                        bad=x["bad"], hero=[v / n for v in x["hero"]], gto=[v / n for v in x["gto"]],
                        tend=_tendency(x["d"]), byact=x["byact"],
                        examples=[{"hand": h, "idx": i, "loss": l} for l, h, i in x["top"][:6] if l >= .05]))
    out.sort(key=lambda x: -x["loss"])
    for x in out:
        x["head"], x["text"] = leak_head(x), leak_text(x)
        x["sure"], x["why"] = leak_sure(x)
    return out


def mine(db: DB, sit: str, pos: str, vs: str) -> dict:
    """Eigene Hände in einer Preflop-Situation neben dem, was der Solver mit denselben Karten getan hätte."""
    spot = {"open": "rfi", "raise": "vs_open", "3bet": "vs_3bet"}[sit]
    sql = ("select d.hand,d.idx,d.action,d.best,d.loss,d.gf,d.gc,d.gb,d.vs,h.cards from decisions d join hands h on h.id=d.hand "
           "where d.street=0 and d.spot=? and d.pos=? order by h.ts")
    rows = [dict(r) for r in db.q(sql, spot, pos)]
    exact = [r for r in rows if r["vs"] == vs]
    pooled = sit != "open" and len(exact) < 10 and len(rows) > len(exact)     # sonst bleiben oft nur ein, zwei Hände
    rows = rows if pooled or sit == "open" else exact
    n = len(rows)
    if not n:
        return {"n": 0}
    d = [[(j == {"f": 0, "x": 1, "c": 1, "b": 2}[r["action"]]) - r[k] for j, k in enumerate(("gf", "gc", "gb"))] for r in rows]
    x = dict(n=n, street=0, spot=spot, tend=_tendency(d), per=sum(r["loss"] for r in rows) / n)
    sure, why = leak_sure(x)
    return dict(n=n, pooled=pooled, head=leak_head(x), sure=sure, why=why, rows=rows, loss=sum(r["loss"] for r in rows),
                hero=sum(r["action"] != "f" for r in rows) / n, gto=sum(1 - r["gf"] for r in rows) / n)


CHECKED = ("cbet", "barrel", "stab", "lead", "limped")      # hier kostet Mitgehen nichts


def leak_head(x: dict) -> str:
    """Schlussfolgerung in einem Satz."""
    t = x["tend"]
    if x["n"] < 5:
        return "Noch zu wenig Fälle für eine Schlussfolgerung"
    if abs(t["diff"]) < .05:
        return "Deine Häufigkeiten passen" if x["per"] < .1 else "Häufigkeiten passen, einzelne Hände sind teuer"
    if x["per"] * x["n"] < .05:
        return "Andere Häufigkeiten als der Solver, aber ohne Verlust"
    word = {"f": "foldest", "c": "limpst" if x["spot"] == "rfi" else "checkst" if x["spot"] in CHECKED else "callst",
            "b": "erhöhst" if x["street"] == 0 or x["spot"] not in CHECKED else "setzt"}
    parts = ([f"{word[t['over']]} zu viel"] if t["overBy"] >= .05 else []) + ([f"{word[t['under']]} zu wenig"] if t["underBy"] >= .05 else [])
    if leak_sure(x)[0] == 1:
        verb, rest = parts[0].split(" ", 1)
        parts[0] = f"{verb} du {rest}"
        return "Bisher " + " und ".join(parts)
    return "Du " + " und ".join(parts)


def leak_sure(x: dict) -> tuple[int, str]:
    """Belastbarkeit 1 bis 3 mit Begründung."""
    n, t, same = x["n"], abs(x["tend"]["t"]), abs(x["tend"]["diff"]) < .05
    if n < 20:
        return 1, "Das kann noch Zufall sein. Ab etwa 20 Fällen wird eine Tendenz sichtbar."
    if same:
        return (3, "Genug Fälle für ein klares Bild.") if n >= 50 else (2, "Mit mehr Händen wird das Bild genauer.")
    if t < 2:
        return 1, "Der Unterschied ist so klein, dass er Zufall sein kann."
    if n >= 50 and t >= 3:
        return 3, "Der Unterschied ist groß und zieht sich durch viele Fälle."
    return 2, "Wahrscheinlich ein echtes Muster, mit mehr Händen wird es sicherer."


def leak_text(x: dict) -> str:
    n, top = x["n"], x["examples"][0]["loss"] if x["examples"] else 0
    if n > 1 and x["loss"] >= .5 and top > .5 * x["loss"]:
        return f"{top / x['loss'] * 100:.0f} % des Verlusts kommen aus einer einzigen Hand."
    return ""


def series(hs) -> list[list]:
    """Verlauf Hand für Hand: Nummer, Ergebnis, ohne All-in-Glück, EV-Verlust, Hand, ohne Rake, Datum."""
    cn = ce = cl = cb = 0.0
    out = []
    for i, h in enumerate(hs, 1):
        cn += h["net"]
        ce += h["evnet"]
        cb += h["back"]
        cl += (h["loss"] or 0) if h["status"] == 2 else 0
        out.append([i, round(cn, 2), round(ce, 2), round(cl, 2), h["id"], round(cn + cb, 2), h["ts"][:16]])
    return out


def full_series(db: DB, f: dict) -> list[list]:
    w, a = where(f)
    return series(db.q(f"select id,ts,net,evnet,back,status,loss from hands h where {w} order by ts,id", *a))


def overview(db: DB, f: dict) -> dict:
    w, a = where(f)
    hs = db.q(f"select id,ts,bb,cur,type,pos,net,evnet,rake,back,status,loss,vpip,pfr,wtsd,wsd,sawflop,ndec from hands h where {w} order by ts,id", *a)
    n = len(hs)
    out: dict = {"hands": n, "stakes": [dict(r) for r in db.q("select type,cur,sb,bb,count(*) n from hands group by type,cur,sb,bb order by n desc")]}
    if not n:
        return out
    solved = [h for h in hs if h["status"] == 2]
    net, ev = sum(h["net"] for h in hs), sum(h["evnet"] for h in hs)
    loss = sum(h["loss"] or 0 for h in solved)
    wd = w + " and h.status=2"             # nur Entscheidungen fertiger Haende, damit alle Summen zusammenpassen
    var = sum((h["evnet"] - ev / n) ** 2 for h in hs) / max(n - 1, 1)
    out["luck"] = {"sum": net - ev, "n": sum(abs(h["net"] - h["evnet"]) > .001 for h in hs), "range": 1.96 * math.sqrt(var * n)}
    out.update(net=net, ev=ev, back=sum(h["back"] for h in hs), per100=net / n * 100, ev100=ev / n * 100, err100=1.96 * math.sqrt(var / n) * 100,
               rake=sum(h["rake"] for h in hs), rake100=sum(h["rake"] for h in hs) / n * 100, solved=len(solved), open=sum(1 for h in hs if h["status"] == 0),
               money=[{"cur": c, "net": sum(h["net"] * h["bb"] / 100 for h in hs if h["cur"] == c)} for c in {h["cur"] for h in hs}],
               loss=loss, loss100=loss / len(solved) * 100 if solved else None, first=hs[0]["ts"], last=hs[-1]["ts"])
    ser = series(hs)
    step = max(1, n // 600)
    out["series"] = ser[::step] + ([ser[-1]] if (n - 1) % step else [])
    d = db.q(f"select d.hand,d.street,d.pos,d.spot,d.action,d.loss,d.grade,d.gf,d.gc,d.gb,d.idx,d.multi from decisions d join hands h on h.id=d.hand where {wd}", *a)
    out["decisions"] = len(d)
    out["grades"] = [sum(1 for r in d if r["grade"] == g) for g in range(5)]
    out["streets"] = [dict(name=STREET[s], n=sum(1 for r in d if r["street"] == s), loss=sum(r["loss"] for r in d if r["street"] == s)) for s in range(4)]
    P = []
    for p in POS:
        x = [h for h in hs if h["pos"] == p]
        if not x:
            continue
        y = [r for r in d if r["pos"] == p]
        P.append(dict(pos=p, n=len(x), net=sum(h["net"] for h in x), ev=sum(h["evnet"] for h in x), vpip=sum(h["vpip"] for h in x) / len(x),
                      pfr=sum(h["pfr"] for h in x) / len(x), loss=sum(r["loss"] for r in y)))
    out["positions"] = P
    # Kennzahlen mit Solver-Vergleich auf denselben Händen
    def freq(name, rows, act, hint=""):
        rows = list(rows)
        if not rows:
            return None
        col = {"f": "gf", "c": "gc", "b": "gb"}
        hero = sum(any({"x": "c"}.get(r["action"], r["action"]) == k for k in act) for r in rows) / len(rows)
        gto = sum(sum(r[col[k]] for k in act) for r in rows) / len(rows)
        return dict(name=name, n=len(rows), hero=hero, gto=gto, hint=hint)
    pre = [r for r in d if r["street"] == 0]
    first = [r for r in pre if r["idx"] == 0]
    no = ("limped",)
    c1 = {r["hand"] for r in d if r["street"] == 1 and r["spot"] == "cbet" and r["action"] == "b"}
    c2 = {r["hand"] for r in d if r["street"] == 2 and r["spot"] == "barrel" and r["action"] == "b"} & c1
    ks = [
        freq("VPIP", (r for r in first if r["spot"] not in no), "cb", "Freiwillig Geld in den Pot"),
        freq("PFR", first, "b", "Preflop erhöht"),
        freq("Open als Erster", (r for r in pre if r["spot"] == "rfi"), "b", "Erhöht, wenn vorher alle folden"),
        freq("Limp als Erster", (r for r in pre if r["spot"] == "rfi"), "c", "Nur mitgegangen, wenn vorher alle folden"),
        freq("3-Bet", (r for r in pre if r["spot"] in ("vs_open", "squeeze")), "b", "Erneut erhöht gegen ein Open"),
        freq("Fold gegen 3-Bet", (r for r in pre if r["spot"] == "vs_3bet"), "f"),
        freq("BB-Verteidigung", (r for r in pre if r["spot"] == "vs_open" and r["pos"] == "BB"), "cb", "Call oder 3-Bet aus dem Big Blind"),
        freq("C-Bet Flop", (r for r in d if r["street"] == 1 and r["spot"] == "cbet"), "b"),
        freq("Zweiter Barrel", (r for r in d if r["street"] == 2 and r["spot"] == "barrel" and r["hand"] in c1), "b", "Nach eigener C-Bet am Flop"),
        freq("Dritter Barrel", (r for r in d if r["street"] == 3 and r["spot"] == "barrel" and r["hand"] in c2), "b", "Nach C-Bet und zweitem Barrel"),
        freq("Fold gegen Flop-Bet", (r for r in d if r["street"] == 1 and r["spot"] == "vs_bet"), "f"),
        freq("Fold gegen Turn-Bet", (r for r in d if r["street"] == 2 and r["spot"] == "vs_bet"), "f"),
        freq("Fold gegen River-Bet", (r for r in d if r["street"] == 3 and r["spot"] == "vs_bet"), "f"),
        freq("Raise gegen Bet", (r for r in d if r["street"] > 0 and r["spot"] == "vs_bet"), "b"),
    ]
    fl = [h for h in hs if h["sawflop"]]
    out["stats"] = [k for k in ks if k]
    if fl:
        sd = [h for h in fl if h["wtsd"]]
        out["showdown"] = dict(flops=len(fl), wtsd=len(sd) / len(fl), wsd=sum(h["wsd"] for h in sd) / len(sd) if sd else None)
    out["worst"] = [dict(r) for r in db.q(
        f"select d.hand,d.idx,d.street,d.spot,d.pos,d.vs,d.action,d.size,d.best,d.bestsize,d.loss,d.grade,d.pot,h.cards,h.board,h.ts "
        f"from decisions d join hands h on h.id=d.hand where {wd} and d.loss>0 order by d.loss desc limit 12", *a)]
    for r in out["worst"]:
        r["title"] = spot_title(r["street"], r["spot"], r["pos"])
    return out


# ------------------------------------------------------------------ Text je Entscheidung

def num(x: float, d: int = 1) -> str:
    return f"{x + math.copysign(1e-9, x):.{d}f}".replace(".", ",").replace("-", "\u2212")


def act_name(a: dict, d: dict) -> str:
    t = a["t"]
    if t != "b":
        return {"f": "Fold", "x": "Check", "c": "Call"}[t]
    facing = d["call"] > 0 or d["street"] == 0
    allin = a["to"] >= d["behind"] + d.get("mine", 0) - .01
    return ("All-in" if allin else "Raise auf" if facing else "Bet") + f" {num(a['to'])} bb"


def fragile_text(d: dict, big: int, safe: int) -> str:
    A = d["detail"]["actions"]
    return (f"Rechnerisch liegt {act_name(A[big], d)} um {num(A[big]['ev'] - A[safe]['ev'], 1)} bb vor {act_name(A[safe], d)}. Das ist ein Bluff mit {num(A[big]['to'] - d.get('mine', 0))} bb Risiko. "
            f"Foldet der Gegner nur etwas seltener, als der Solver annimmt, verlierst du damit. Darum gilt hier {act_name(A[safe], d)} als beste Aktion.")


def explain(d: dict) -> list[str]:
    x, out = d["detail"], []
    A = x["actions"]
    mix = [f"{act_name(a, d)} {a['freq'] * 100:.0f} %" for a in sorted(A, key=lambda a: -a["freq"]) if a["freq"] >= .05]
    best, me = A[d["best"]], A[d["action"]]
    if d["loss"] > 0:
        out.append(f"Mit dieser Hand spielt der Solver {' oder '.join([', '.join(mix[:-1]), mix[-1]] if len(mix) > 1 else mix)}. "
                   f"{act_name(me, d)} kostet im Schnitt {num(d['loss'], 2)} bb gegenüber {act_name(best, d)}.")
    elif (gap := best["ev"] - me["ev"]) >= .005:
        out.append(f"Knapp: {act_name(me, d)} liegt nur {num(gap, 2)} bb hinter {act_name(best, d)}. Das zählt nicht als Fehler. Der Solver spielt {' oder '.join([', '.join(mix[:-1]), mix[-1]] if len(mix) > 1 else mix)}.")
    else:
        out.append(f"Kein messbarer Verlust. Der Solver spielt {' oder '.join([', '.join(mix[:-1]), mix[-1]] if len(mix) > 1 else mix)}.")
    if fr := fragile(d):
        out.append(fragile_text(d, *fr))
    if d["call"] > 0:
        need = d["call"] / max(d["pot"] + d["call"] - d.get("rake", 0), .01)
        more = d["street"] < 3 and d["behind"] > d["call"] + .5      # kommt noch Geld in den Pot?
        s = f"Der Call kostet {num(d['call'])} bb für einen Pot von {num(d['pot'])} bb, das braucht " + ("nach Rake " if d.get("rake") else "") + f"{need * 100:.0f} % Equity."
        if "equity" in x:
            s += f" Gegen die angenommene Range hast du {x['equity'] * 100:.0f} %."
            if more and x["equity"] < need - .01 and best["t"] == "c":
                s += " Der Call lohnt sich trotzdem, weil auf späteren Straßen noch Geld dazukommt."
            elif more and x["equity"] > need + .03 and best["t"] == "f":
                s += " Trotzdem Fold: Auf späteren Straßen kannst du diese Equity nicht voll realisieren."
        out.append(s)
    elif "equity" in x:
        out.append(f"Deine Hand hat {x['equity'] * 100:.0f} % Equity, deine ganze Range {x['rangeEq'] * 100:.0f} %.")
    if x["kind"] == "post" and me["t"] == "b" and best["t"] == "b" and d["loss"] > 0 and d["action"] != d["best"]:
        out.append("Setzen ist richtig, nur die Größe passt nicht." )
    if x["kind"] == "post":
        agg = sum(a["range"] for a in A if a["t"] == "b") * 100
        out.append(f"Über die ganze Range {'erhöht' if d['call'] > 0 else 'setzt'} der Solver hier in {agg:.0f} % der Fälle.")
        m = x["meta"]
        if m.get("players", 2) > 2:
            out.append("Mehrwege-Pot: vereinfachter Baum, das Ergebnis ist eine Näherung.")
        if m.get("expl", 0) > 1:
            out.append(f"Die Lösung ist nur auf {num(m['expl'])} % vom Pot genau, kleine Verluste nicht überbewerten.")
    elif d["street"] == 0 and d["spot"] in ("limp_raise", "squeeze", "iso"):
        out.append("Ranges für Limper und Caller sind angenommen, weil der Solver diese Züge selbst kaum spielt.")
    return out
