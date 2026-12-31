"""Lokaler Webserver. Hört nur auf 127.0.0.1."""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import random
import re
import socket
import threading
import time
import urllib.parse
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

from . import analyze as A
from . import stats, why
from .cards import card, parse_range, percent
from .db import DB, unpack, CLOSE, OK, act_key, close_kinds, judge
from .engine import Engine, EngineError
from .parser import MAX_BYTES, HandError, parse_text, read_files
from .paths import PLAN, STATIC, TABLES
from .worker import Worker

for typ, end in (("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg"), ("font/woff2", ".woff2")):
    mimetypes.add_type(typ, end)      # Windows liest die Typen aus der Registry, dort stehen oft falsche
ROUND = 10   # Aufgaben je Übungsrunde
GAP = 8      # so viele andere Versuche, bevor eine falsch gelöste in einer gemischten Runde wiederkommt
TOPICS = [   # id, Titel, Leitfrage, Straßen, Situationen (leer: alle)
    ("open", "Den Pot eröffnen", "Spielst du die Hand, und wenn ja: Raise oder Limp?", (0,), ("rfi", "iso", "limped", "limp_raise")),
    ("defend", "Gegen Raises vor dem Flop", "Lohnt sich der Call, oder ist es ein Fold oder eine 3-Bet?", (0,), ()),
    ("flopbet", "Am Flop selbst setzen", "Trifft das Board deine Range oder die des Gegners?", (1,), ("cbet", "barrel", "stab", "lead")),
    ("flopdef", "Am Flop gegen eine Bet", "Stimmt der Preis, und wie oft bist du vorne?", (1,), ()),
    ("turn", "Am Turn", "Weiter Druck machen oder den Pot klein halten?", (2,), ()),
    ("river", "Am River", "Keine Karte kommt mehr: Value, Bluff oder aufgeben?", (3,), ()),
]


class Bad(Exception):
    pass


class Study:
    """Freier Solver-Reiter und Preflop-Charts, eigener Engine-Prozess."""

    def __init__(self, db: DB, worker: Worker):
        self.db, self.worker = db, worker
        self.post: Engine | None = None
        self.pre: Engine | None = None
        self.state: dict = {"status": "leer"}
        self.lock = threading.Lock()
        self.used = time.time()
        self.run_id = 0
        threading.Thread(target=self._reaper, daemon=True).start()

    def _reaper(self):
        while True:
            time.sleep(30)
            if time.time() - self.used > 900 and self.state["status"] != "rechnet":
                with self.lock:
                    for e in (self.post, self.pre):
                        if e:
                            e.close()
                    self.post = self.pre = None
                    if self.state["status"] == "fertig":
                        self.state = {"status": "leer", "hinweis": "Der Spot wurde nach 15 Minuten aus dem Speicher genommen."}

    def chart(self, n: int, stack: float, path: list[int]) -> dict:
        self.used = time.time()
        with self.lock:
            if not self.pre:
                self.pre = Engine()
                self.presolver = A.Solver(self.pre, self.db)     # merkt sich den geladenen Baum, sonst rechnet jeder Klick neu
            eng, sv = self.pre, self.presolver
        names = ["LJ", "HJ", "CO", "BTN", "SB", "BB"][-n:] if n < 6 else ["UTG", "HJ", "CO", "BTN", "SB", "BB"]
        if n == 2:
            names = ["BTN", "BB"]
        rank = {"SB": 0, "BB": 1} if n > 2 else {"BB": 0, "BTN": 1}
        S = {"names": names, "stack": [stack] * n, "contrib": [0.0] * (n - 2) + [.5, 1.0], "folded": [False] * n, "vol": [False] * n,
             "post": [rank.get(p, i + 2) for i, p in enumerate(names)], "range": [[1.0] * 169] * n, "dead": 0.0, "cur": 1.0,
             "lastRaise": 1.0, "raises": 0, "aggr": -1, "toAct": 0, "nTo": n}
        rake = A.rake_for({"type": "cash"}, self.db.settings())
        with eng.lock:
            r = sv.pre(A.pre_request(S, stack, rake, [], False), path)
        r["names"] = names
        return r

    def solve(self, q: dict) -> None:
        cfg = self._config(q)
        with self.lock:
            self.run_id += 1
            rid = self.run_id
            if self.post:
                self.post.close()
            self.post = eng = Engine()
            self.state = {"status": "rechnet", "of": cfg[0]["iterations"], "it": 0, "expl": None, "pos": q["pos"], "seit": time.time()}
        self.used = time.time()

        def work():
            self.worker.preempt()
            try:
                with self.worker.hold:
                    self.worker.release()
                    if rid != self.run_id:
                        return
                    r = None
                    for i, c in enumerate(cfg):
                        r = eng.call("post", on_progress=lambda p: self.state.update(it=p["progress"], of=p["of"], expl=p["expl"])
                                     if rid == self.run_id else None, progress=True, **c)
                        if "toobig" not in r:
                            break
                if rid != self.run_id:
                    return
                if "toobig" in r:
                    self.state = {"status": "fehler", "text": "Der Baum passt nicht in den Speicher. Nimm engere Ranges oder weniger Einsatzgrößen."}
                    return
                self.state = {"status": "fertig", "it": r["iterations"], "expl": r["exploitability"], "ev": r["evs"], "sek": r["seconds"],
                              "mem": r["mem"], "pos": q["pos"], "vereinfacht": i, "board": cfg[0]["board"], "pot": cfg[0]["pot"], "run": rid}
            except EngineError as e:
                if rid == self.run_id:
                    self.state = {"status": "fehler", "text": str(e)}
            finally:
                self.used = time.time()
        threading.Thread(target=work, daemon=True).start()

    def _config(self, q: dict) -> list[dict]:
        bd = q.get("board") or []
        if not 3 <= len(bd) <= 5 or len(set(bd)) != len(bd):
            raise Bad("Das Board braucht 3 bis 5 verschiedene Karten.")
        try:
            [card(c) for c in bd]
        except (ValueError, IndexError):
            raise Bad("Eine Boardkarte ist nicht lesbar.")
        rs = []
        for r in q["ranges"]:
            if isinstance(r, str):
                try:
                    r = parse_range(r)
                except (ValueError, IndexError) as e:
                    raise Bad(f"Range nicht lesbar: {e}")
            r = [float(x) for x in r]
            if len(r) != 1326 or not any(r):
                raise Bad("Eine Range ist leer.")
            rs.append(r)
        pot, st = float(q["pot"]), [float(x) for x in q["stacks"]]
        if not 0 < pot <= 10000 or any(not 0 < s <= 10000 for s in st):
            raise Bad("Pot und Stacks müssen größer als 0 sein.")
        n = len(rs)
        if not 2 <= n <= 4 or len(st) != n:
            raise Bad("Es braucht 2 bis 4 Spieler.")
        rake = A.rake_for({"type": "cash"}, self.db.settings()) if q.get("rake", True) else {"pct": 0}
        side = q.get("pots") or None
        if side and abs(sum(x["amt"] for x in side) - pot) > .02:      # Pot von Hand geändert
            side = None
        cfg = A.post_configs(bd, pot, st, rs, q.get("line") or [], q.get("donk") or [True] * n, rake, budget=2.0, pots=side)
        z = q.get("sizes")
        if z and n == 2:
            f = lambda k: sorted({min(10.0, max(.05, float(x) / 100)) for x in z.get(k, [])})[:4]
            for c in cfg[:1]:
                for s in range(3):
                    for p in range(2):
                        k = ("flop", "turn", "river")[s]
                        no = s == len(bd) - 3 and q.get("donk") and not q["donk"][p]     # darf nicht anspielen
                        c["sizes"][s][p].update(bet=[] if no else f(k) or [.75], max=2)
                        c["sizes"][s][p]["raise"] = f("raise") or [.5]
        for c in cfg:
            c["mem"] = 950
        return cfg

    def node(self, path: list) -> dict:
        self.used = time.time()
        if not self.post or self.state["status"] != "fertig":
            raise Bad("Es ist kein Spot gelöst.")
        return self.post.call("postnode", path=path, ev=True, br=False, equity=True)


class App:
    def __init__(self):
        self.db = DB()
        self.worker = Worker(self.db)
        self.study = Study(self.db, self.worker)

    def close(self) -> None:
        self.worker.close()
        for e in (self.study.post, self.study.pre):
            if e:
                e.kill()

    # ---- GET
    def state(self, q):
        c = {r["status"]: r["n"] for r in self.db.q("select status,count(*) n from hands group by status")}
        left_post = self.db.q("select count(*) n from hands where status=0 and sawflop=1")[0]["n"]
        rough = self.db.q("select count(*) n from hands where draft=1")[0]["n"]
        now = dict(self.worker.now)
        if now:
            now["sek"] = int(time.time() - now.pop("since"))
        return {"offen": c.get(0, 0), "offenFlop": left_post, "vorlaeufig": rough, "fertig": c.get(2, 0), "fehler": c.get(-1, 0), "jetzt": now,
                "pause": self.db.settings()["paused"], "kalibriert": (TABLES / "realization.txt").exists()}

    def overview(self, q):
        r = stats.overview(self.db, q)
        r["leaks"] = stats.leaks(self.db, q)
        return r

    def hands(self, q):
        w, a = stats.where(q)
        sort = {"ts": "h.ts desc", "loss": "(h.status=2) desc, h.loss desc", "net": "h.net", "win": "h.net desc", "pot": "h.pot desc"}.get(q.get("sort"), "h.ts desc")
        if q.get("pos"):
            w += " and h.pos=?"
            a.append(q["pos"])
        if q.get("grade") == "ok":
            w += " and h.status=2 and h.worst<=1"
        elif q.get("grade"):
            w += " and h.worst>=?"
            a.append(int(q["grade"]))
        if q.get("made"):
            w += " and h.made=?"
            a.append(int(q["made"]))
        if q.get("flop"):
            w += " and h.sawflop=1"
        if q.get("spot"):
            st, sp, ps = (q["spot"].split(":") + ["", ""])[:3]
            w += " and exists(select 1 from decisions d where d.hand=h.id and d.street=? and d.spot=?" + (" and d.pos='BB'" if ps == "BB" else " and d.pos<>'BB'" if sp == "vs_open" else "") + ")"
            a += [int(st), sp]
        if q.get("text"):
            t = q["text"].strip().replace(" ", "").replace("10", "T") if len(q["text"].strip()) <= 6 else q["text"].strip()
            if m := re.fullmatch(r"([2-9tjqka])([2-9tjqka])([so]?)", t, re.I):          # AK, AKs, QQ
                x, y = m[1].upper(), m[2].upper()
                w += " and (h.cards like ? or h.cards like ?)" + {"s": " and substr(h.cards,2,1)=substr(h.cards,5,1)", "o": " and substr(h.cards,2,1)<>substr(h.cards,5,1)"}.get(m[3].lower(), "")
                a += [f"{x}_ {y}_", f"{y}_ {x}_"]
            else:
                w += " and h.id like ?"
                a.append(f"%{t}%")
        n = self.db.q(f"select count(*) n from hands h where {w}", *a)[0]["n"]
        off = max(0, int(q.get("offset", 0)))
        rows = self.db.q(f"select id,ts,cur,sb,bb,type,pos,cards,board,net,evnet,pot,status,loss,worst,ndec,note,players,made from hands h where {w} order by {sort}, h.id limit 100 offset ?", *a, off)
        made = {r["made"]: r["n"] for r in self.db.q("select made,count(*) n from hands where made is not null group by made")}
        return {"n": n, "rows": [dict(r) for r in rows], "made": made}

    def hand(self, q):
        r = self.db.q("select * from hands where id=?", q.get("id", ""))
        if not r:
            raise Bad("Diese Hand gibt es nicht.")
        r = dict(r[0])
        r["data"] = unpack(r["data"])
        ds = []
        for d in self.db.q("select detail from decisions where hand=? order by idx", r["id"]):
            d = unpack(d["detail"])
            d["title"] = stats.spot_title(d["street"], d["spot"], d["pos"])
            d["text"] = [t.replace(" %", "\u00a0%").replace(" bb", "\u00a0bb") for t in stats.explain(d)]
            s = d["detail"].pop("start", None)
            d["detail"]["hasStart"] = bool(s) or d["street"] > 0
            ds.append(d)
        r["decisions"] = ds
        r["data"]["types"] = self.db.types(r["data"])
        return r

    def start(self, q):
        """Ausgangslage einer Straße für den Solver-Reiter."""
        for d in self.db.q("select detail from decisions where hand=? and street=? order by idx", q["id"], int(q["street"])):
            s = unpack(d["detail"])["detail"].get("start")
            if s:
                return s
        raise Bad("Zu dieser Straße gibt es keine gespeicherte Lösung.")

    def chart(self, q):
        n, st = int(q.get("n", 6)), float(q.get("stack", 100))
        if not 2 <= n <= 6 or not 5 <= st <= 300:
            raise Bad("2 bis 6 Spieler, 5 bis 300 bb.")
        return self.study.chart(n, st, [int(x) for x in q.get("path", "").split(",") if x != ""])

    def series(self, q):
        return {"series": stats.full_series(self.db, q)}

    def mine(self, q):
        if q.get("sit") not in ("open", "raise", "3bet"):
            raise Bad("Unbekannte Situation.")
        return stats.mine(self.db, q["sit"], q.get("pos", ""), q.get("vs", ""))

    def plan(self, q):
        """Ziel-Ranges, nach denen gespielt werden soll. Fehlt die Datei, zeigt die Oberfläche nichts davon."""
        return {"charts": json.loads(PLAN.read_text(encoding="utf-8")) if PLAN.is_file() else []}

    # ---- Üben
    def train(self, q):
        """Eine Aufgabe mit der ganzen Hand und dem letzten Versuch."""
        hand, idx = q["hand"], int(q["idx"])
        if not self.db.q("select 1 from decisions where hand=? and idx=?", hand, idx):
            raise Bad("Diese Aufgabe gibt es nicht mehr.")
        r = self.db.q("select ts,answer,ok,loss from practice where hand=? and idx=? order by id desc limit 1", hand, idx)
        return {"hand": self.hand({"id": hand}), "idx": idx, "last": dict(r[0]) if r else None}

    def _pool(self) -> list[dict]:
        """Übbare Entscheidungen in Spielreihenfolge. state: new, ok, close oder wrong nach dem letzten Versuch.
        Wo jeder Zug praktisch gleich gut ist, gibt es nichts zu üben."""
        seen = {(r["hand"], r["idx"]): r for r in self.db.q("select * from practice where id in (select max(id) from practice group by hand,idx)")}
        rows = [dict(r) for r in self.db.q(
            "select d.hand,d.idx,d.street,d.spot,d.loss,d.grade,d.detail,h.ts,h.cards from decisions d join hands h on h.id=d.hand "
            "where (d.loss>0 or d.freq<.9) and d.multi=0 order by h.ts,d.hand,d.idx")]
        rows = [r for r in rows if not close_kinds(unpack(r.pop("detail")))[1]]
        for r in rows:
            p = seen.get((r["hand"], r["idx"]))
            r["try"], r["state"] = (p["id"], ("wrong", "ok", "close")[p["ok"]]) if p else (0, "new")
            r["topic"] = next(t[0] for t in TOPICS if r["street"] in t[3] and (not t[4] or r["spot"] in t[4]))
        return rows

    def _mix(self, rows: list[dict]) -> list[dict]:
        """Bis zu drei fällige Fehler, dazu neue (teure öfter), Rest was am längsten her ist."""
        last = self.db.q("select coalesce(max(id),0) n from practice")[0]["n"]
        out = sorted((r for r in rows if r["state"] == "wrong" and last - r["try"] >= GAP), key=lambda r: r["try"])[:3]
        new = [r for r in rows if r["state"] == "new"]
        while new and len(out) < ROUND:
            out.append(new.pop(random.choices(range(len(new)), weights=[.05 + min(r["loss"], 3) for r in new])[0]))
        got = {(r["hand"], r["idx"]) for r in out}
        old = sorted((r for r in rows if r["state"] != "new" and (r["hand"], r["idx"]) not in got), key=lambda r: (r["state"] != "wrong", r["try"]))
        out += old[:ROUND - len(out)]
        random.shuffle(out)
        return out

    def round(self, q):
        """Aufgaben für eine Runde. kind: mix, wrong, worst, topic (id) oder day (id)."""
        rows, kind, x = self._pool(), q.get("kind", "mix"), q.get("id", "")
        title = "Gemischte Runde"
        if kind == "wrong":
            title, out = "Deine offenen Fehler", sorted((r for r in rows if r["state"] == "wrong"), key=lambda r: r["try"])[:ROUND]
        elif kind == "worst":
            title = "Deine teuersten Entscheidungen"
            out = sorted((r for r in rows if r["grade"] >= 3), key=lambda r: (r["state"] in ("ok", "close"), -r["loss"]))[:ROUND]
        elif kind == "topic":
            title = next((t[1] for t in TOPICS if t[0] == x), "")
            out = self._mix([r for r in rows if r["topic"] == x])
        elif kind == "day":
            title = f"Session vom {x[8:10]}.{x[5:7]}.{x[:4]}"
            day = [r for r in rows if r["ts"][:10] == x]
            pick = sorted(day, key=lambda r: ({"new": 0, "wrong": 1, "ok": 2, "close": 2}[r["state"]], r["try"]))[:ROUND]
            out = [r for r in day if r in pick]          # wieder in der Reihenfolge, in der gespielt wurde
        else:
            out = self._mix(rows)
        if not out:
            raise Bad("In dieser Auswahl gibt es keine Aufgaben.")
        return {"kind": kind, "id": x, "title": title, "tasks": [{k: r[k] for k in ("hand", "idx", "state", "loss")} for r in out]}

    def lobby(self, q):
        """Startseite zum Üben: Themen, Sessions und was schon sitzt."""
        rows = self._pool()
        mini = lambda x: dict(states=[r["state"] for r in x], lost=sum(r["loss"] for r in x), back=sum(r["loss"] for r in x if r["state"] in ("ok", "close")))
        days = []
        for r in self.db.q("select substr(ts,1,10) day, count(*) n, sum(net) net from hands group by 1 order by 1 desc"):
            t = [x for x in rows if x["ts"][:10] == r["day"]]
            if t:
                days.append(dict(day=r["day"], hands=r["n"], net=r["net"], **mini(t)))
        fan = sorted((r for r in rows if r["state"] in ("new", "wrong")), key=lambda r: -r["loss"]) or rows
        hands = list(dict.fromkeys((r["hand"], r["cards"]) for r in fan))[:12]
        return dict(all=mini(rows), topics=[dict(id=t[0], title=t[1], ask=t[2], **mini([r for r in rows if r["topic"] == t[0]])) for t in TOPICS],
                    days=days, worst=mini([r for r in rows if r["grade"] >= 3]), fan=[c for _, c in random.sample(hands, min(4, len(hands)))])

    def answer(self, q):
        """Antwort bewerten und in der Historie festhalten."""
        r = self.db.q("select detail,street from decisions where hand=? and idx=?", q["hand"], int(q["idx"]))
        if not r:
            raise Bad("Diese Aufgabe gibt es nicht mehr.")
        d = unpack(r[0]["detail"])
        acts, i = d["detail"]["actions"], int(q["action"])
        if not 0 <= i < len(acts):
            raise Bad("Diese Aktion gibt es hier nicht.")
        best, loss, ok = judge(d, i)
        self.db.x("insert into practice(ts,hand,idx,street,answer,best,loss,ok) values(?,?,?,?,?,?,?,?)",
                  time.time(), q["hand"], int(q["idx"]), r[0]["street"], act_key(acts[i]), act_key(best), loss, ok)
        h = self.db.q("select cards,data from hands where id=?", q["hand"])[0]
        return {"state": ("wrong", "ok", "close")[ok], "loss": loss, "near": close_kinds(d)[0],
                "why": why.why(d, h["cards"], i, best, unpack(h["data"])["players"], ok == 0)}

    def practice(self, q):
        """Historie und Leistung im Übungsmodus."""
        rows = self._pool()
        P = [dict(r) for r in self.db.q(
            "select p.*, h.cards, h.board, d.pos, d.spot, d.vs from practice p left join hands h on h.id=p.hand "
            "left join decisions d on d.hand=p.hand and d.idx=p.idx order by p.id desc")]
        for p in P:
            p["title"] = stats.spot_title(p["street"], p["spot"], p["pos"]) if p["spot"] else "Hand gelöscht"
        summ = lambda x: dict(n=len(x), ok=sum(r["ok"] == OK for r in x), close=sum(r["ok"] == CLOSE for r in x), loss=sum(r["loss"] for r in x))
        return dict(all=summ(P), last=summ(P[:20]), before=summ(P[20:40]), streets=[summ([p for p in P if p["street"] == s]) for s in range(4)],
                    pool=len(rows), new=sum(r["state"] == "new" for r in rows), wrong=sum(r["state"] == "wrong" for r in rows),
                    rows=P[:300])

    def settings(self, q):
        return self.db.settings()

    def study_state(self, q):
        return self.study.state

    # ---- POST
    def import_(self, name: str, data: bytes) -> dict:
        files, skipped = read_files(name, data)
        new = dup = 0
        bad: list[dict] = []
        for fn, text in files:
            good, b = parse_text(text)
            bad += [{**x, "datei": fn} for x in b]
            if not good and not b:
                skipped.append(f"{fn}: keine Hände gefunden")
            for h, raw in good:
                if self.db.add_hand(h, raw):
                    new += 1
                else:
                    dup += 1
        self.worker.wake.set()
        return {"neu": new, "doppelt": dup, "abgelehnt": len(bad), "gruende": bad[:20], "uebersprungen": skipped[:20]}

    def _interrupt(self, fn=lambda: None):
        """Laufende Hand abbrechen, sie bleibt offen. fn läuft, solange nichts gerechnet wird."""
        self.worker.preempt()
        got = self.worker.hold.acquire(timeout=10)     # belegt der Solver-Reiter den Platz, rechnet der Hintergrund ohnehin nicht
        try:
            return fn()
        finally:
            if got:
                self.worker.hold.release()
            self.worker.release()

    def post(self, path: str, q: dict):
        if path == "/api/study":
            self.study.solve(q)
            return self.study.state
        if path == "/api/study/node":
            return self.study.node(q.get("path", []))
        if path == "/api/train/answer":
            return self.answer(q)
        if path == "/api/settings":
            cur = self.db.settings()
            if "rake" in q:
                rk = {k: float(q["rake"].get(k, cur["rake"][k])) for k in cur["rake"]}
                if not (0 <= rk["pct"] <= 20 and all(v >= 0 for v in rk.values())):
                    raise Bad("Rake muss zwischen 0 und 20 % liegen.")
                self.db.set("rake", rk)
            if "threads" in q:
                self.db.set("threads", max(0, min(64, int(q["threads"]))))
            if "fast" in q:
                self.db.set("fast", bool(q["fast"]))
            if "paused" in q:
                self.db.set("paused", bool(q["paused"]))
                if q["paused"]:
                    self._interrupt()
                self.worker.wake.set()
            return self.db.settings()
        if path == "/api/resolve":
            sql = "update hands set status=0, draft=0" + (" where id=?" if q.get("id") else "")
            n = self._interrupt(lambda: self.db.x(sql, *([q["id"]] if q.get("id") else [])))
            self.worker.wake.set()
            return {"n": n}
        if path == "/api/delete":
            if q.get("confirm") != "LOESCHEN":
                raise Bad("Bestätigung fehlt.")
            def wipe():
                self.db.x("delete from decisions")
                self.db.x("delete from practice")
                self.db.x("delete from opp")
                return self.db.x("delete from hands")
            return {"n": self._interrupt(wipe)}
        raise KeyError(path)


PAGE = """<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Leak Finder</title><link rel="icon" href="/icon.svg" type="image/svg+xml"><link rel="stylesheet" href="/style.css">{head}</head>
<body><header><span class="brand">Leak Finder</span></header><main>{body}</main><script type="module" src="/i18n.js"></script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    app: App | None = None        # fehlt, solange der Rechenkern gebaut und die Datenbank geöffnet wird
    problem: str | None = None    # Grund, falls der Start gescheitert ist
    told = threading.Event()      # der Grund ist im Browser angekommen
    stop = staticmethod(lambda: None)
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _ok_host(self) -> bool:
        # Schutz gegen fremde Webseiten, die auf den lokalen Server zugreifen wollen
        host = (self.headers.get("Host") or "").split(":")[0]
        o = self.headers.get("Origin")
        return host in ("localhost", "127.0.0.1") and (not o or urllib.parse.urlparse(o).hostname in ("localhost", "127.0.0.1")
                                                        and urllib.parse.urlparse(o).port == self.server.server_address[1])

    def _send(self, code: int, body: bytes, typ: str, cache: str = "no-store"):
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, x, code=200):
        self._send(code, json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode(), "application/json; charset=utf-8")

    def _run(self, fn):
        try:
            self._json(fn())
        except (Bad, HandError) as e:
            self._json({"fehler": str(e)}, 400)
        except EngineError as e:
            self._json({"fehler": f"Solver: {e}"}, 500)
        except (KeyError, ValueError, TypeError, IndexError) as e:
            logging.info("Anfrage %s: %r", self.path, e)
            self._json({"fehler": "Ungültige Anfrage."}, 400)
        except BrokenPipeError:
            pass
        except Exception:
            logging.exception("Anfrage %s", self.path)
            self._json({"fehler": "Interner Fehler, siehe leakfinder.log im Nutzerordner."}, 500)

    def do_GET(self):
        if not self._ok_host():
            return self._json({"fehler": "Nur lokal erreichbar."}, 403)
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/health":
            return self._json({"app": "leakfinder", "bereit": self.app is not None})
        if self.app is None and (u.path == "/" or u.path.startswith("/api/")):
            return self._waiting(u.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        api = {"/api/state": "state", "/api/overview": "overview", "/api/hands": "hands", "/api/hand": "hand", "/api/start": "start",
               "/api/chart": "chart", "/api/mine": "mine", "/api/plan": "plan", "/api/series": "series", "/api/train": "train", "/api/round": "round", "/api/lobby": "lobby", "/api/practice": "practice", "/api/settings": "settings", "/api/study": "study_state"}
        if u.path in api:
            return self._run(lambda: getattr(self.app, api[u.path])(q))
        p = "index.html" if u.path == "/" else urllib.parse.unquote(u.path).lstrip("/")
        f = (STATIC / p).resolve()
        if not f.is_relative_to(STATIC.resolve()) or not f.is_file():
            return self._send(404, b"Nicht gefunden", "text/plain; charset=utf-8")
        t = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        self._send(200, f.read_bytes(), t + ("; charset=utf-8" if t.startswith("text") or "javascript" in t else ""), "no-cache")

    def _waiting(self, path: str):
        if path != "/":
            return self._json({"fehler": self.problem or "Leak Finder wird noch vorbereitet."}, 503)
        if self.problem:
            page = PAGE.format(head="", body=f"<h1>Leak Finder startet nicht</h1><p>{escape(self.problem)}</p><p>Einzelheiten stehen in leakfinder.log im Nutzerordner.</p>")
        else:
            page = PAGE.format(head='<meta http-equiv="refresh" content="1">', body="<h1>Leak Finder wird vorbereitet</h1><p>Beim ersten Start wird der Rechenkern gebaut. Das kann eine Minute dauern.</p>")
        self._send(200, page.encode(), "text/html; charset=utf-8")
        if self.problem:
            self.told.set()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not self._ok_host():
            self.close_connection = True
            return self._json({"fehler": "Nur lokal erreichbar."}, 403)
        if n > MAX_BYTES:
            self.close_connection = True
            return self._json({"fehler": "Datei ist zu groß."}, 413)
        body = self.rfile.read(n)
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/quit":
            # Den eigenen Kopf kann eine fremde Seite nicht mitschicken, ohne vorher zu fragen, und die Frage lehnt der Server ab
            if self.headers.get("X-LeakFinder") != "quit":
                return self._json({"fehler": "Nur lokal erreichbar."}, 403)
            self.close_connection = True
            self._json({"ok": True})
            return self.stop()
        if self.app is None:
            return self._waiting(u.path)
        if u.path == "/api/import":
            name = re.sub(r"[^\w .()\-]", "_", urllib.parse.unquote(self.headers.get("X-Name", "datei.txt")))[:200]
            return self._run(lambda: self.app.import_(name, body))
        self._run(lambda: self.app.post(u.path, json.loads(body or b"{}")))


class Server(ThreadingHTTPServer):
    """Belegt den Port sofort beim Anlegen. Ist er vergeben, gibt es einen OSError."""
    daemon_threads = True
    allow_reuse_address = os.name != "nt"      # unter Windows hieße das: zwei Programme teilen sich den Port
    allow_reuse_port = False

    def __init__(self, port: int):
        super().__init__(("127.0.0.1", port), Handler)

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        TCPServer.server_bind(self)            # ohne die Namenssuche der Elternklasse, die auf manchen Rechnern lange hängt
        self.server_name, self.server_port = self.server_address[:2]
