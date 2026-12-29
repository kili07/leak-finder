"""Hand-History-Parser für GGPoker (Cash, Turnier) und PokerStars-ähnliche Texte.

Regeln für das Geld (gelernt am echten GG-Export, siehe Projekt Kassensturz):
    posts/calls/bets X  -> Einsatz der Straße += X
    raises X to Y       -> Einsatz der Straße  = Y
    Uncalled bet X      -> Einsatz der Straße -= X
    Summe Einsätze == Total pot;  Summe Gewinne == Total pot - Abzüge
Eine Hand, die nicht auf den Cent aufgeht, wird abgelehnt und gemeldet.
Beträge sind ganze Cent (bei Turnieren Chips mal 100).
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime

M = r"[$€£¥]?(?P<{0}>[\d.,]+)"
RE_HEAD = re.compile(r"^(?P<site>Poker|PokerStars|PokerStars Zoom|PokerStars Game) ?(?:Hand|Game)? ?#(?P<id>\w+):\s+(?P<rest>.+)$")
RE_STAKES = re.compile(r"\((?P<cur>[$€£¥])?(?P<sb>[\d.,]+)/[$€£¥]?(?P<bb>[\d.,]+)(?:\((?P<ante>[\d.,]+)\))?(?: [A-Z]{3})?\)")
RE_TS = re.compile(r"(\d{4}/\d{2}/\d{2}\s+\d{1,2}:\d{2}:\d{2})")
RE_TABLE = re.compile(r"^Table '(?P<name>[^']*)'\s*(?:(?P<max>\d+)-max)?.*?(?:Seat #(?P<btn>\d+) is the button)?\s*$")
RE_SEAT = re.compile(r"^Seat (?P<seat>\d+): (?P<name>.+?) \(" + M.format("stack") + r" in chips(?:, .*?bounty)?\)(?P<out> is sitting out)?")
RE_POST = re.compile(r"^(?P<name>.+?): posts (?P<kind>small blind|big blind|small & big blinds|the ante|ante|straddle|missed blind|dead blind|dead)\s*(?:of )?" + M.format("amt"))
RE_DEALT = re.compile(r"^Dealt to (?P<name>.+?)(?:\s+\[(?P<cards>[^\]]+)\])?\s*$")
RE_ACT = re.compile(r"^(?P<name>.+?): (?P<verb>folds|checks|calls|bets|raises)(?:\s+" + M.format("amt") + r")?(?:\s+to\s+" + M.format("to") + r")?(?P<allin>\s+and is all-in)?(?:\s+\[.*\])?\s*$")
RE_UNC = re.compile(r"^Uncalled bet \(" + M.format("amt") + r"\) returned to (?P<name>.+?)\s*$")
RE_COL = re.compile(r"^(?P<name>.+?) collected " + M.format("amt") + r" from (?:the )?(?:main |side )?pot")
RE_SHOW = re.compile(r"^(?P<name>.+?): (?:shows|mucks) \[(?P<cards>[^\]]+)\]")
RE_FEE = re.compile(r"^(?P<name>.+?): Pays Cashout Risk \(" + M.format("amt") + r"\)")
RE_CARDS = re.compile(r"\[([^\]]+)\]")
RE_POT = re.compile(r"^Total pot " + M.format("pot"))
RE_RAKE = re.compile(r"(Rake|Jackpot|Bingo|Fortune|Tax)\s+[$€£¥]?([\d.,]+)")
RE_LABEL = re.compile(r"^Seat (?P<seat>\d+): .+? \((?P<l>button|small blind|big blind)\)")
RE_SUMSHOW = re.compile(r"^Seat (?P<seat>\d+): .+?(?:showed|mucked) \[(?P<cards>[^\]]+)\]")

LATE = ["CO", "HJ", "LJ", "UTG+2", "UTG+1"]
CARD = re.compile(r"^[2-9TJQKA][cdhs]$")
MAX_BYTES = 200 * 1024 * 1024


class HandError(Exception):
    pass


def cents(s: str) -> int:
    return int(round(float(s.replace(",", "")) * 100))


def position_names(n: int) -> list[str]:
    """Im Uhrzeigersinn ab Button."""
    if n == 2:
        return ["BTN", "BB"]
    mid = [""] * (n - 3)
    for i in range(len(mid)):
        mid[len(mid) - 1 - i] = LATE[i] if i < len(LATE) else f"UTG+{i}"
    if len(mid) >= 3:
        mid[0] = "UTG"
        for i in range(1, len(mid) - 3):
            mid[i] = f"UTG+{i}"
    return ["BTN", "SB", "BB"] + mid


def split_hands(text: str):
    cur: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufeff", "").split("\n"):
        if RE_HEAD.match(line):
            if cur:
                yield "\n".join(cur).strip()
            cur = [line]
        elif cur:
            cur.append(line)
    if cur:
        yield "\n".join(cur).strip()


def _cards(s: str) -> list[str]:
    c = s.split()
    for x in c:
        if not CARD.match(x):
            raise HandError(f"Unlesbare Karte: {x}")
    return c


def parse_hand(raw: str, hero_name: str | None = None) -> dict:
    lines = raw.split("\n")
    m = RE_HEAD.match(lines[0])
    if not m:
        raise HandError("Kopfzeile nicht erkannt")
    rest = m["rest"]
    if "Hold'em No Limit" not in rest:
        raise HandError("Nur No Limit Hold'em wird unterstützt")
    st = RE_STAKES.search(rest)
    ts = RE_TS.search(rest)
    if not st or not ts:
        raise HandError("Blinds oder Zeit nicht erkannt")
    tourney = "Tournament" in rest
    h: dict = {
        "id": m["id"], "site": "PokerStars" if m["site"].startswith("PokerStars") else "GGPoker",
        "ts": datetime.strptime(ts[1], "%Y/%m/%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S"),
        "sb": cents(st["sb"]), "bb": cents(st["bb"]), "cur": "" if tourney else (st["cur"] or "$"),
        "type": "tourney" if tourney else "cash", "table": "", "max": None, "button": None,
    }
    if h["bb"] <= 0:
        raise HandError("Big Blind fehlt")
    if tourney:
        t = re.search(r"Tournament #(\d+)", rest)
        h["tourney"] = t[1] if t else ""
    players: list[dict] = []
    by: dict[str, dict] = {}
    acts: list[dict] = []
    street = 0
    com: dict[str, int] = {}
    inv: dict[str, int] = {}
    board: list[str] = []
    fees: dict[str, int] = {}
    pot = None
    labels: dict[int, str] = {}
    summary = False
    dealt = None
    ncol = 0
    runs = 1

    def pay(name, amt):
        com[name] = com.get(name, 0) + amt
        inv[name] = inv.get(name, 0) + amt

    for line in lines[1:]:
        line = line.strip()
        if not line:
            continue
        if line.startswith("*** "):
            if "SUMMARY" in line:
                summary = True
            for i, w in enumerate(("FLOP", "TURN", "RIVER"), 1):
                if w in line:
                    if line.startswith(("*** SECOND", "*** THIRD")):
                        runs = max(runs, 3 if "THIRD" in line else 2)
                        break
                    g = RE_CARDS.findall(line)
                    c = _cards(g[-1]) if g else []
                    board = c if i == 1 else board + c[-1:]
                    street = i
                    com = {}
            continue
        if summary:
            if (x := RE_POT.match(line)):
                pot = cents(x["pot"])
                for n, a in RE_RAKE.findall(line):
                    fees[n.lower()] = fees.get(n.lower(), 0) + cents(a)
            elif (x := RE_LABEL.match(line)):
                labels[int(x["seat"])] = x["l"]
            if (x := RE_SUMSHOW.match(line)):
                for p in players:
                    if p["seat"] == int(x["seat"]) and not p["cards"]:
                        p["cards"] = _cards(x["cards"])
            continue
        if (x := RE_TABLE.match(line)):
            h["table"] = x["name"]
            h["max"] = int(x["max"]) if x["max"] else None
            h["button"] = int(x["btn"]) if x["btn"] else None
        elif not acts and (x := RE_SEAT.match(line)):
            if x["out"] and h["site"] == "PokerStars":
                continue
            p = {"name": x["name"], "seat": int(x["seat"]), "stack": cents(x["stack"]), "cards": None, "col": 0, "fee": 0}
            players.append(p)
            by[p["name"]] = p
        elif (x := RE_POST.match(line)):
            n, a, k = x["name"], cents(x["amt"]), x["kind"]
            if n not in by:
                raise HandError(f"Unbekannter Spieler: {n}")
            if "ante" in k or k in ("dead", "dead blind", "missed blind"):
                inv[n] = inv.get(n, 0) + a
                acts.append({"p": n, "s": 0, "t": "ante", "amt": a})
            elif k == "small & big blinds":
                inv[n] = inv.get(n, 0) + a - h["bb"]
                pay(n, h["bb"])
                acts += [{"p": n, "s": 0, "t": "ante", "amt": a - h["bb"]}, {"p": n, "s": 0, "t": "post", "amt": h["bb"], "to": h["bb"]}]
            else:
                pay(n, a)
                acts.append({"p": n, "s": 0, "t": "post", "amt": a, "to": com[n], "kind": k})
        elif (x := RE_UNC.match(line)):
            pay(x["name"], -cents(x["amt"]))
        elif (x := RE_COL.match(line)):
            if x["name"] not in by:
                raise HandError(f"Unbekannter Gewinner: {x['name']}")
            by[x["name"]]["col"] += cents(x["amt"])
            ncol += 1
        elif (x := RE_FEE.match(line)):
            if x["name"] in by:
                by[x["name"]]["fee"] += cents(x["amt"])
        elif (x := RE_DEALT.match(line)):
            if x["cards"] and x["name"] in by:
                by[x["name"]]["cards"] = _cards(x["cards"])
                dealt = dealt or x["name"]
        elif (x := RE_SHOW.match(line)):
            if x["name"] in by:
                by[x["name"]]["cards"] = _cards(x["cards"])
                by[x["name"]]["shown"] = True
        elif (x := RE_ACT.match(line)):
            n, v = x["name"], x["verb"]
            if n not in by:
                raise HandError(f"Unbekannter Spieler: {n}")
            a = {"p": n, "s": street, "t": {"folds": "f", "checks": "x", "calls": "c"}.get(v, "b"), "amt": 0, "to": com.get(n, 0)}
            if v == "raises":
                if not x["to"]:
                    raise HandError("Raise ohne Zielbetrag")
                a["amt"] = cents(x["to"]) - com.get(n, 0)
            elif v in ("calls", "bets"):
                if not x["amt"]:
                    raise HandError("Einsatz ohne Betrag")
                a["amt"] = cents(x["amt"])
            if a["amt"]:
                pay(n, a["amt"])
                a["to"] = com[n]
            if x["allin"]:
                a["allin"] = True
            acts.append(a)

    if len(players) < 2:
        raise HandError("Weniger als zwei Spieler gefunden")
    hero = hero_name if hero_name in by else "Hero" if "Hero" in by else dealt
    if not hero:
        raise HandError("Eigener Spieler nicht erkennbar")
    if not by[hero]["cards"]:
        raise HandError("Eigene Karten fehlen")
    if pot is None:
        raise HandError("Zusammenfassung mit Total pot fehlt")
    if sum(inv.values()) != pot:
        raise HandError(f"Einsätze {sum(inv.values()) / 100:.2f} passen nicht zum Pot {pot / 100:.2f}")
    col = sum(p["col"] for p in players)
    if col != pot - sum(fees.values()):
        raise HandError(f"Gewinne {col / 100:.2f} passen nicht zu Pot minus Abzügen {(pot - sum(fees.values())) / 100:.2f}")
    known = [c for p in players if p["cards"] for c in p["cards"]] + board
    if len(known) != len(set(known)):
        raise HandError("Eine Karte kommt doppelt vor")

    seats = sorted(p["seat"] for p in players)
    btn = h["button"]
    if btn is None:
        raise HandError("Button fehlt")
    if btn in seats:
        i = seats.index(btn)
        order = seats[i:] + seats[:i]
        sb = any(a.get("kind") == "small blind" for a in acts)
        bb = next((by[a["p"]]["seat"] for a in acts if a.get("kind") == "big blind"), None)
        if len(seats) > 2 and not sb and bb == order[1]:      # Small Blind fehlt: Platz zählt trotzdem mit
            pn = position_names(len(seats) + 1)
            names = dict(zip(order, pn[:1] + pn[2:]))
        else:
            names = dict(zip(order, position_names(len(seats))))
    else:  # leerer Button-Platz: Blinds bleiben, es gibt keinen BTN
        o = [s for s in seats if s > btn] + [s for s in seats if s < btn]
        names = dict(zip(o, position_names(len(seats) + 1)[1:]))
    for p in players:
        p["pos"] = names[p["seat"]]
        p["inv"] = inv.get(p["name"], 0)
        p["net"] = p["col"] - p["inv"] - p["fee"]
        p["hero"] = p["name"] == hero
    if btn in seats:
        want = {"button": "BTN", "small blind": "SB", "big blind": "BB"}
        for s, l in labels.items():
            if s in names and names[s] != want[l] and not (len(players) == 2 and names[s] == "BTN"):
                raise HandError(f"Position von Platz {s} widerspricht der Zusammenfassung")
    h.update(players=players, actions=acts, board=board, pot=pot, fees=fees, hero=hero, runs=runs,
             showdown=len({p["name"] for p in players if p["inv"] > 0} - {a["p"] for a in acts if a["t"] == "f"}) >= 2)
    return h


def read_files(name: str, data: bytes) -> tuple[list[tuple[str, str]], list[str]]:
    """Text aus .txt oder .zip lesen. Nichts wird auf die Platte entpackt."""
    if len(data) > MAX_BYTES:
        raise HandError("Datei ist zu groß")
    if data[:4] != b"PK\x03\x04":
        return [(name, _decode(data))], []
    out, skipped, total = [], [], 0
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise HandError("ZIP ist nicht lesbar") from e
    if len(z.infolist()) > 20000:
        raise HandError("ZIP enthält zu viele Dateien")
    for i in z.infolist():
        if i.is_dir():
            continue
        if not i.filename.lower().endswith((".txt", ".log")):
            skipped.append(f"{i.filename}: kein Text")
            continue
        total += i.file_size
        if total > MAX_BYTES or (i.compress_size and i.file_size / i.compress_size > 200):
            raise HandError("ZIP ist entpackt zu groß")
        with z.open(i) as f:
            b = f.read(MAX_BYTES + 1)
        out.append((i.filename, _decode(b)))
    return out, skipped


def _decode(b: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16" if b[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "latin-1"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("latin-1")


def parse_text(text: str, hero: str | None = None):
    """Liefert (Hände mit Rohtext, Fehler)."""
    good, bad = [], []
    for raw in split_hands(text):
        try:
            good.append((parse_hand(raw, hero), raw))
        except HandError as e:
            bad.append({"id": (RE_HEAD.match(raw.split("\n")[0]) or {"id": "?"})["id"], "grund": str(e)})
        except Exception as e:  # eine kaputte Hand darf den Import nicht stoppen
            bad.append({"id": "?", "grund": f"{type(e).__name__}: {e}"})
    return good, bad
