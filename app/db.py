"""SQLite: Hände, Entscheidungen, Ergebnisspeicher der Engine, Einstellungen."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import uuid
import zlib
from contextlib import closing
from pathlib import Path

from .paths import OLD_DB, data_dir

log = logging.getLogger("db")

SCHEMA = """
create table if not exists hands(
  id text primary key, site text, ts text, type text, cur text, sb integer, bb integer, tbl text, players integer,
  pos text, cards text, board text, net real, evnet real, rake real, pot real, wsd integer, wtsd integer, sawflop integer,
  vpip integer, pfr integer, raw text, data blob, status integer default 0, note text, loss real, worst integer, ndec integer,
  imported real, solved text);
create index if not exists hands_ts on hands(ts);
create index if not exists hands_status on hands(status);
create table if not exists decisions(
  hand text, idx integer, street integer, spot text, pos text, vs text, pot real, tocall real, eff real, action text, size real,
  loss real, freq real, grade integer, best text, bestsize real, gf real, gc real, gb real, multi integer, detail blob,
  primary key(hand, idx));
create index if not exists dec_spot on decisions(street, spot);
create table if not exists cache(k text primary key, v blob);
create table if not exists settings(k text primary key, v text);
create table if not exists practice(
  id integer primary key, ts real, hand text, idx integer, street integer, answer text, best text, loss real, ok integer);
create index if not exists practice_dec on practice(hand, idx);
create table if not exists opp(site text, name text, hand text, vpip integer, pfr integer, primary key(site, name, hand));
"""
DEFAULTS = {"rake": {"pct": 5, "cap": 0, "feeAt": 30, "fee": 1}, "threads": 0, "paused": False, "fast": False}


def pack(x) -> bytes:
    return zlib.compress(json.dumps(x, separators=(",", ":")).encode(), 6)


def unpack(b: bytes):
    return json.loads(zlib.decompress(b))


def fees_back(h: dict) -> float:
    """Was man ohne Rake und Jackpot-Abzug zusätzlich bekommen hätte (bb): Anteil am Gewinn mal Abzüge."""
    col = sum(p["col"] for p in h["players"])
    me = next(p["col"] for p in h["players"] if p["hero"])
    return sum(h["fees"].values()) * me / col / h["bb"] if col else 0.0


def rank_hand(cards: list[str]) -> int:
    """Bestes Blatt aus 5 bis 7 Karten: 0 High Card, 1 Paar, 2 zwei Paare, 3 Drilling, 4 Straße, 5 Flush, 6 Full House,
    7 Vierling, 8 Straight Flush, 9 Royal Flush."""
    R = "23456789TJQKA"
    n = sorted((sum(c[0] == r for c in cards) for r in R), reverse=True)

    def top(rs):         # höchste Karte der besten Straße, 0 wenn keine. Das Ass zählt auch als Eins
        v = {R.index(r) + 2 for r in rs} | ({1} if "A" in rs else set())
        return max((h for h in range(5, 15) if all(h - k in v for k in range(5))), default=0)

    flush = next((x for x in ([c[0] for c in cards if c[1] == s] for s in "cdhs") if len(x) >= 5), None)
    if flush and (t := top(flush)):
        return 9 if t == 14 else 8
    if n[0] == 4:
        return 7
    if n[0] == 3 and n[1] >= 2:
        return 6
    if flush:
        return 5
    if top({c[0] for c in cards}):
        return 4
    return 3 if n[0] == 3 else 2 if n[1] == 2 else 1 if n[0] == 2 else 0


def made_hand(h: dict) -> int | None:
    """Eigenes Blatt mit den Boardkarten, die man selbst noch gesehen hat. None ohne Flop."""
    hero = next(p for p in h["players"] if p["hero"])
    out = next((a["s"] for a in h["actions"] if a["p"] == h["hero"] and a["t"] == "f"), 3)
    board = h["board"][:(0, 3, 4, 5)[out]]
    return rank_hand(hero["cards"] + board) if len(board) >= 3 else None


def opp_rows(h: dict) -> list[tuple]:
    """Je Gegner mit eigener Entscheidung vor dem Flop: freiwillig dabei, erhöht."""
    out = []
    for p in h["players"]:
        t = [a["t"] for a in h["actions"] if a["p"] == p["name"] and a["s"] == 0 and a["t"] in "fxcb"]
        if t and not p["hero"]:
            out.append((h["site"], p["name"], h["id"], int("c" in t or "b" in t), int("b" in t)))
    return out


MIN_HANDS = 10


def opp_type(n: int, vpip: int, pfr: int) -> str | None:
    """Grobe Einordnung. Wenige Hände werden zum Schnitt gezogen (27 % gespielt), damit Zufall nicht gleich eine Farbe ergibt."""
    if n < MIN_HANDS:
        return None
    v = (vpip + 2.7) / (n + 10)
    return "tight" if v <= .21 else "normal" if v < .33 else "raise" if pfr >= vpip / 2 else "call"


def act_key(a: dict) -> str:
    return a["t"] if a["t"] != "b" else f"b{a['to']:.4g}"


def find_act(A: list[dict], key: str) -> int | None:
    """Aktion zu einer gespeicherten Antwort; bei Einsätzen die nächste Größe, höchstens 25 % daneben."""
    if key[0] != "b":
        return next((i for i, a in enumerate(A) if a["t"] == key), None)
    to = float(key[1:])
    c = [(abs(a["to"] - to), i) for i, a in enumerate(A) if a["t"] == "b"]
    return min(c)[1] if c and min(c)[0] <= .25 * to else None


OK, WRONG, CLOSE = 1, 0, 2      # Spalte practice.ok


def fragile(d: dict) -> tuple[int, int] | None:
    """Bluff mit mehr als dem Pot, der nur knapp vorn liegt: (Bluff, Aktion mit weniger Risiko), sonst None.
    Foldet der Gegner nur 3 Prozentpunkte seltener als angenommen, verliert so ein Bluff. So genau kennt niemand die
    Ranges, also gilt er nicht als beste Aktion."""
    A = d["detail"]["actions"]
    top = max(range(len(A)), key=lambda i: A[i]["ev"])
    risk = lambda a: a["to"] - d.get("mine", 0) if a["t"] == "b" else 0
    if not d["street"] or risk(A[top]) <= d["pot"] or d["detail"].get("equity", 1) >= .25:
        return None
    alt = max((i for i in range(len(A)) if risk(A[i]) <= d["pot"]), key=lambda i: A[i]["ev"], default=None)
    if alt is None or A[top]["ev"] - A[alt]["ev"] >= .03 * (d["pot"] + risk(A[top])):
        return None
    return top, alt


def best_of(d: dict) -> int:
    A = d["detail"]["actions"]
    f = fragile(d)
    return f[1] if f else max(range(len(A)), key=lambda i: A[i]["ev"])


def margin(d: dict) -> float:
    """Unterschied in bb, der nicht als Fehler zählt: 2 % vom Pot, dabei 0,15 bis 0,5 bb. In sehr großen
    Pots mindestens 1 %, genauer rechnet der Solver dort nicht."""
    return max(.15, min(.5, .02 * d["pot"]), .01 * d["pot"])


def close_kinds(d: dict) -> tuple[list[str], bool]:
    """Züge (f Fold, p Check oder Call, b Einsatz), die kaum schlechter sind als der beste. Zweiter Wert: ob das auf jede Aktion zutrifft."""
    A = d["detail"]["actions"]
    lim = A[best_of(d)]["ev"] - margin(d)
    near = list(dict.fromkeys(kind(a) for a in A if a["ev"] >= lim))
    return near, all(a["ev"] >= lim for a in A) or len(near) == len({kind(a) for a in A})


def kind(a: dict) -> str:
    return a["t"] if a["t"] in "fb" else "p"


def judge(d: dict, i: int) -> tuple[dict, float, int]:
    """Beste Aktion, Verlust und Urteil. Knapp: verschiedene Züge sind praktisch gleich gut. Nur Fehler haben einen Verlust."""
    A = d["detail"]["actions"]
    best = A[best_of(d)]
    loss = max(0.0, best["ev"] - A[i]["ev"])
    if loss <= margin(d):
        return best, 0.0, CLOSE if len(close_kinds(d)[0]) > 1 else OK
    if A[i]["freq"] >= .35:       # der Solver mischt hier selbst
        return best, 0.0, OK if kind(A[i]) == kind(best) else CLOSE
    return best, loss, WRONG


def take_over(old: Path, new: Path) -> bool:
    """Hände aus der früheren Ablage einmalig kopieren. Die alte Datei wird nur gelesen, eine vorhandene neue nie angefasst.

    Misslingt die Kopie, gibt es einen Fehler statt einer leeren Datenbank. Sonst kämen die Hände nie mehr herüber.
    """
    if new.exists() or not old.is_file():
        return False
    part = new.with_name(f"{new.name}.{uuid.uuid4().hex}.tmp")
    try:
        # Die Kopie von SQLite nimmt auch mit, was noch in der -wal-Datei steht
        with closing(sqlite3.connect(f"{old.resolve().as_uri()}?mode=ro", uri=True)) as a, closing(sqlite3.connect(part)) as b:
            a.backup(b)
        try:
            os.link(part, new)      # schlägt fehl, wenn es den Namen schon gibt; Umbenennen würde überschreiben
        except FileExistsError:
            return False
        except OSError:             # Dateisystem ohne Links
            if new.exists():
                return False
            os.rename(part, new)
    finally:
        for end in ("", "-wal", "-shm", "-journal"):
            Path(f"{part}{end}").unlink(missing_ok=True)
    log.info("Hände übernommen aus %s nach %s", old, new)
    return True


def default_db() -> Path:
    new = data_dir() / "leakfinder.db"
    if OLD_DB and not os.environ.get("LEAKFINDER_DATA_DIR"):      # ein eigens gewählter Ordner beginnt leer
        take_over(OLD_DB, new)
    return new


class DB:
    def __init__(self, path=None):
        self.path = str(path or os.environ.get("GP_DB") or default_db())
        self.lock = threading.RLock()
        self.c = sqlite3.connect(self.path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.execute("pragma journal_mode=wal")
        self.c.execute("pragma synchronous=normal")
        self.c.executescript(SCHEMA)
        if "back" not in [r[1] for r in self.c.execute("pragma table_info(hands)")]:
            # Datenbank aus einer älteren Fassung: Spalte ergänzen und aus den gespeicherten Händen füllen
            self.c.execute("alter table hands add column back real not null default 0")
            for r in self.c.execute("select id,data from hands").fetchall():
                self.c.execute("update hands set back=? where id=?", (fees_back(unpack(r["data"])), r["id"]))
        if "made" not in [r[1] for r in self.c.execute("pragma table_info(hands)")]:
            self.c.execute("alter table hands add column made integer")
            for r in self.c.execute("select id,data from hands").fetchall():
                self.c.execute("update hands set made=? where id=?", (made_hand(unpack(r["data"])), r["id"]))
        if "draft" not in [r[1] for r in self.c.execute("pragma table_info(hands)")]:
            # 1: Ergebnis aus dem Schnellmodus, die genaue Rechnung steht noch aus
            self.c.execute("alter table hands add column draft integer not null default 0")
        if not self.c.execute("select 1 from opp limit 1").fetchone():
            for r in self.c.execute("select data from hands").fetchall():
                self.c.executemany("insert or ignore into opp values(?,?,?,?,?)", opp_rows(unpack(r["data"])))
        self.c.commit()

    def close(self) -> None:
        """Danach steht alles in der einen Datei, ohne -wal und -shm daneben."""
        with self.lock:
            self.c.close()

    def types(self, h: dict) -> dict:
        """Gegnertypen aus allen anderen Händen mit demselben Spieler. GG vergibt je Tisch neue Namen."""
        out = {}
        for p in h["players"]:
            if not p["hero"]:
                r = self.q("select count(*) n, coalesce(sum(vpip),0) v, coalesce(sum(pfr),0) p from opp where site=? and name=? and hand<>?", h["site"], p["name"], h["id"])[0]
                out[p["name"]] = dict(n=r["n"], vpip=r["v"] / r["n"] if r["n"] else 0, pfr=r["p"] / r["n"] if r["n"] else 0, type=opp_type(r["n"], r["v"], r["p"]))
        return out

    def q(self, sql: str, *a) -> list[sqlite3.Row]:
        with self.lock:
            return self.c.execute(sql, a).fetchall()

    def x(self, sql: str, *a) -> int:
        with self.lock, self.c:
            return self.c.execute(sql, a).rowcount

    # Ergebnisspeicher
    def get(self, k: str):
        r = self.q("select v from cache where k=?", k)
        return unpack(r[0]["v"]) if r else None

    def put(self, k: str, v) -> None:
        self.x("insert or replace into cache values(?,?)", k, pack(v))

    def settings(self) -> dict:
        s = json.loads(json.dumps(DEFAULTS))
        for r in self.q("select k,v from settings"):
            s[r["k"]] = json.loads(r["v"])
        return s

    def set(self, k: str, v) -> None:
        self.x("insert or replace into settings values(?,?)", k, json.dumps(v))

    def add_hand(self, h: dict, raw: str) -> bool:
        hero = next(p for p in h["players"] if p["hero"])
        me = [a for a in h["actions"] if a["p"] == h["hero"]]
        pre = [a for a in me if a["s"] == 0]
        folded = any(a["t"] == "f" for a in me)
        sawflop = bool(h["board"]) and not any(a["t"] == "f" for a in pre)
        wtsd = sawflop and h["showdown"] and not folded
        bb = h["bb"]
        with self.lock, self.c:
            r = self.c.execute(
                "insert or ignore into hands(id,site,ts,type,cur,sb,bb,tbl,players,pos,cards,board,net,evnet,rake,pot,wsd,wtsd,"
                "sawflop,vpip,pfr,raw,data,imported,back,made) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (h["id"], h["site"], h["ts"], h["type"], h["cur"], h["sb"], bb, h["table"], len(h["players"]), hero["pos"],
                 " ".join(hero["cards"]), " ".join(h["board"]), hero["net"] / bb, hero["net"] / bb,
                 sum(h["fees"].values()) * hero["inv"] / h["pot"] / bb, h["pot"] / bb, int(wtsd and hero["col"] > 0), int(wtsd),
                 int(sawflop), int(any(a["t"] in "cb" for a in pre)), int(any(a["t"] == "b" for a in pre)), raw, pack(h), time.time(), fees_back(h), made_hand(h)))
            if r.rowcount > 0:
                self.c.executemany("insert or ignore into opp values(?,?,?,?,?)", opp_rows(h))
            return r.rowcount > 0

    def _rejudge(self, hid: str, decs: list[dict]) -> None:
        """Geübte Antworten einer neu berechneten Hand am neuen Ergebnis messen."""
        for r in self.c.execute("select id,idx,answer from practice where hand=?", (hid,)).fetchall():
            if r["idx"] < len(decs):
                A = decs[r["idx"]]["detail"]["actions"]
                i = find_act(A, r["answer"])
                if i is not None:
                    best, loss, ok = judge(decs[r["idx"]], i)
                    self.c.execute("update practice set best=?, loss=?, ok=? where id=?", (act_key(best), loss, ok, r["id"]))

    def save_result(self, hid: str, decs: list[dict], note: str | None, evnet: float | None, status: int, ver: str, draft: bool = False) -> None:
        with self.lock, self.c:
            self.c.execute("delete from decisions where hand=?", (hid,))
            for i, d in enumerate(decs):
                A = d["detail"]["actions"]
                g = {t: sum(a["freq"] for a in A if a["t"] in t) for t in ("f", "xc", "b")}
                b = A[d["best"]]
                self.c.execute("insert into decisions values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    hid, i, d["street"], d["spot"], d["pos"], d["vs"], d["pot"], d["call"], d["eff"], d["played"]["t"], d["played"]["to"],
                    d["loss"], d["freq"], d["grade"], b["t"], b["to"], g["f"], g["xc"], g["b"],
                    int(d["detail"].get("meta", {}).get("players", 2) > 2), pack(d)))
            self._rejudge(hid, decs)
            self.c.execute("update hands set status=?, note=?, loss=?, worst=?, ndec=?, evnet=coalesce(?,net), solved=?, draft=? where id=?", (
                status, note, sum(d["loss"] for d in decs), max((d["grade"] for d in decs), default=None), len(decs), evnet, ver, int(draft), hid))
