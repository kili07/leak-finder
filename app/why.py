"""Erklärungen in Worten: warum eine Antwort falsch war und die beste Aktion besser ist.

Der Solver nennt keine Gründe. Sie werden hier aus seinen Ranges abgeleitet: was der Gegner halten kann, was davon
besser oder schlechter ist, was der Call kostet und welche Hände derselben Familie weitergespielt werden."""
from __future__ import annotations

from . import stats
from .cards import CLASS, CLASS_INDEX, COMBOS, DESC, RANKS, card
from .db import fragile

ONE = {"2": "Zwei", "3": "Drei", "4": "Vier", "5": "Fünf", "6": "Sechs", "7": "Sieben", "8": "Acht", "9": "Neun", "T": "Zehn", "J": "Bube", "Q": "Dame", "K": "König", "A": "Ass"}
MANY = {"2": "Zweien", "3": "Dreien", "4": "Vieren", "5": "Fünfen", "6": "Sechsen", "7": "Siebenen", "8": "Achten", "9": "Neunen", "T": "Zehnen", "J": "Buben", "Q": "Damen", "K": "Könige", "A": "Asse"}
BUCKET = ["", "Paare", "zwei Paare", "Drillinge", "Straßen", "Flushs", "Full Houses", "Vierlinge", "Straight Flushs"]
OWN = ["", "", "zwei Paare", "einen Drilling", "eine Straße", "einen Flush", "ein Full House", "einen Vierling", "einen Straight Flush"]
ORDER = ["SB", "BB", "UTG", "UTG+1", "UTG+2", "LJ", "HJ", "CO", "BTN"]      # Reihenfolge nach dem Flop


# ---------------------------------------------------------------- Blätter
def _straight(ranks) -> int:
    v = set(ranks) | ({-1} if 12 in ranks else set())
    return max((h for h in range(3, 13) if all(h - k in v for k in range(5))), default=-1)


def score(cards) -> tuple:
    """Vergleichbarer Wert des besten Blatts aus 5 bis 7 Karten (Zahlen 0 bis 51)."""
    cnt = [0] * 13
    suit = [[], [], [], []]
    for c in cards:
        cnt[c >> 2] += 1
        suit[c & 3].append(c >> 2)
    fl = next((sorted(s, reverse=True) for s in suit if len(s) >= 5), None)
    if fl and (t := _straight(fl)) >= 0:
        return 8, t
    by = sorted((r for r in range(13) if cnt[r]), key=lambda r: (-cnt[r], -r))
    n = [cnt[r] for r in by]
    if n[0] == 4:
        return 7, by[0], max(r for r in by if r != by[0])
    if n[0] == 3 and len(n) > 1 and n[1] >= 2:
        return 6, by[0], max(r for r in by[1:] if cnt[r] >= 2)
    if fl:
        return 5, *fl[:5]
    if (t := _straight(by)) >= 0:
        return 4, t
    if n[0] == 3:
        return 3, by[0], *sorted(by[1:], reverse=True)[:2]
    if n[0] == 2 and len(n) > 1 and n[1] == 2:
        return 2, by[0], by[1], max(r for r in by if r not in by[:2])
    if n[0] == 2:
        return 1, by[0], *sorted(by[1:], reverse=True)[:3]
    return 0, *by[:5]


def bucket(hole, board, s=None) -> int:
    """Was die eigenen Karten beitragen: 0 nichts, 1 Paar und so weiter. Ein Paar auf dem Board zählt nicht mit."""
    s = s or score([*hole, *board])
    b = [c >> 2 for c in board]
    if s[0] >= 4:
        return s[0] if len(board) < 5 or s > score(board) else 0
    pocket = hole[0] >> 2 == hole[1] >> 2
    if s[0] == 3:
        return 3 if b.count(s[1]) < 3 else 0
    return min(2, sum(b.count(p) < 2 for p in s[1:1 + s[0]])) if s[0] else int(pocket)


def draws(hole, board) -> tuple[bool, int]:
    """Flushdraw und Zahl der Kartenwerte, die eine Straße voll machen. Nur, wenn eigene Karten beteiligt sind."""
    if len(board) > 4:
        return False, 0
    a = [*hole, *board]
    fd = any(sum(c & 3 == s for c in a) == 4 and any(c & 3 == s for c in hole) for s in range(4))
    ra, rb = {c >> 2 for c in a}, {c >> 2 for c in board}
    if _straight(ra) >= 0:
        return fd, 0
    return fd, sum(_straight(ra | {r}) > _straight(rb | {r}) for r in range(13))


def own_hand(hole, board) -> str:
    """Eigenes Blatt im Akkusativ, z. B. 'Top Pair mit Dame als Beikarte'."""
    k, (fd, st) = bucket(hole, board), draws(hole, board)
    b = sorted({c >> 2 for c in board}, reverse=True)
    hi, lo = max(hole[0] >> 2, hole[1] >> 2), min(hole[0] >> 2, hole[1] >> 2)
    if k == 1:
        if hi == lo:
            name = f"ein Overpair ({MANY[RANKS[hi]]})" if hi > b[0] else f"ein Paar {MANY[RANKS[hi]]} unter der höchsten Boardkarte"
        else:
            p = next(r for r in (hi, lo) if r in b)
            o = lo if p == hi else hi
            i = b.index(p)
            name = ("Top Pair" if i == 0 else "das zweite Paar" if i == 1 else f"nur ein Paar {MANY[RANKS[p]]}, auf dem Board liegen höhere Karten") + (f" mit {ONE[RANKS[o]]} als Beikarte" if i < 2 else "")
    else:
        name = OWN[k] if k else "nur das, was für alle auf dem Board liegt" if score([*hole, *board])[0] >= 4 else ""
    d = " und ".join(x for x in ("einen Flushdraw" if fd and k < 5 else "", ("einen offenen Straßendraw" if st > 1 else "einen Gutshot") if st and k < 4 else "") if x)
    if not name:
        return ("noch kein Paar, aber " + d) if d else f"kein Paar, nur {ONE[RANKS[hi]]} hoch"
    return name + (", dazu " + d if d else "")


# ---------------------------------------------------------------- Worte statt Prozent
def of10(p: float) -> str:
    n = round(p * 10)
    return "fast nie" if p < .05 else "fast immer" if p > .95 else f"in etwa {max(1, min(9, n))} von 10 Fällen"


def compare(need: float, have: float) -> tuple[str, str]:
    """Zwei Anteile so, dass der Unterschied sichtbar bleibt."""
    if abs(need - have) >= .1 and round(need * 10) != round(have * 10) and have >= .05:
        return f"{max(1, round(need * 10))} von 10", f"etwa {max(1, round(have * 10))}"
    return f"{need * 100:.0f} von 100", f"etwa {have * 100:.0f}"


def listing(x: list[str]) -> str:
    return " und ".join([", ".join(x[:-1]), x[-1]] if len(x) > 1 else x)


def bbs(v: float) -> str:
    return f"{v:.1f}".replace(".", ",").removesuffix(",0") + " bb"


# ---------------------------------------------------------------- Fehlerart und Merksatz
def head(me: dict, best: dict, d: dict) -> str:
    a, b, spot = me["t"], best["t"], d["spot"]
    if a == b == "b":
        return "Zu klein gesetzt" if best["to"] > me["to"] else "Zu groß gesetzt"
    if d["street"] == 0 and spot in ("rfi", "iso"):
        if a == "c":
            return "Gelimpt statt erhöht" if b == "b" else "Zu locker mitgegangen"
        if a == "f":
            return "Zu eng gefoldet"
        return "Zu aggressiv gespielt" if b != "f" else "Zu locker eröffnet" if spot == "rfi" else "Zu locker erhöht"
    return {"cf": "Zu locker gecallt", "bf": "Zu locker erhöht", "fc": "Zu früh aufgegeben", "fb": "Zu früh aufgegeben", "cb": "Zu passiv gespielt", "xb": "Zu passiv gespielt",
            "bc": "Zu aggressiv gespielt", "bx": "Zu aggressiv gespielt", "fx": "Verschenkt: Check kostet nichts"}.get(a + b, "")


def rule(me: dict, best: dict, d: dict, strong: bool = True) -> str:
    a, b, spot, st = me["t"], best["t"], d["spot"], d["street"]
    eq = d["detail"].get("equity", .5)
    if a == b == "b":
        return "Erst fragen, wer zahlen soll. Dann die Größe wählen."
    if st == 0:
        if spot == "rfi":
            return {"cb": "Als Erster im Pot: erhöhen oder folden.", "cf": "Als Erster im Pot: erhöhen oder folden.", "bf": "Je mehr Spieler hinter dir, desto besser muss die Hand sein.",
                    "fb": "Je weniger Spieler hinter dir, desto mehr Hände darfst du eröffnen.", "bc": "Nicht jede spielbare Hand ist stark genug für einen Raise.", "fc": "Je weniger Spieler hinter dir, desto mehr Hände darfst du spielen."}.get(a + b, "")
        return {"cf": "Vor dem Call fragen: Welche schlechteren Hände hat er überhaupt?", "bf": "Vor einem Raise fragen: Was callt noch, und schlage ich das?",
                "fc": "Beim Folden immer auf den Preis schauen" + (", vor allem im Big Blind." if d["pos"] == "BB" else "."), "fb": "Starke Hände nicht aus Vorsicht wegwerfen." if strong else "Manche Hände lohnen sich nur als Raise, weil der andere oft foldet.",
                "bx": "Im Big Blind ohne Raise: Mit mittelmäßigen Händen umsonst den Flop ansehen.",
                "cb": "Starke Hände bauen den Pot schon vor dem Flop." if strong else "Manche Hände lohnen sich nur als Raise, weil der andere oft foldet.",
                "xb": "Starke Hände bauen den Pot schon vor dem Flop.", "bc": "Hände, die gern den Flop sehen, müssen den Pot nicht aufblasen."}.get(a + b, "")
    return {"cf": "Ein Call braucht einen Grund: guter Preis, Draw oder schlechtere Hände beim Gegner.", "bf": "Raise nur, wenn Schlechteres callt oder Besseres foldet.",
            "fc": "Du musst nicht meistens gewinnen, nur oft genug für den Preis.", "fb": "Du musst nicht meistens gewinnen, nur oft genug für den Preis.",
            "cb": "Wenn Schlechteres zahlt, lass es zahlen." if strong else "Wer mit dem Blatt allein nicht gewinnt, sollte bluffen oder folden, nicht callen.", "xb": "Vor jedem Check fragen: Was zahlt noch, und was foldet?",
            "bc": "Mittelstarke Hände wollen einen kleinen Pot.", "bx": "Mittelstarke Hände wollen einen kleinen Pot." if .4 <= eq < .65 else "Stark heißt nicht immer setzen. Erst fragen, was noch zahlt." if eq >= .65 else "Nicht jede schwache Hand ist ein guter Bluff.", "fx": "Nie folden, wenn Check möglich ist."}.get(a + b, "")


# ---------------------------------------------------------------- Preflop
def spell(runs: list, names: dict, fam: list) -> str:
    """'KJo und besser', 'AA und KK', 'A5s bis A3s'. Leer, wenn alles gespielt wird oder das Muster zu zerstückelt ist."""
    if not runs or len(runs) > 2 or sum(map(len, runs)) == len(fam):
        return ""
    first = names[fam[0]]
    return listing([x[0] if len(x) == 1 else f"{x[-1]} und besser" if x[0] == first else f"{x[0]} bis {x[-1]}" if len(x) > 2 else listing(x) for x in runs])


def family(cls: int, reach: list, play: list) -> tuple[str, str, bool]:
    """Hände derselben Familie (gleiche hohe Karte, gleich suited oder nicht; oder Paare), die hier gespielt werden."""
    r, c = divmod(cls, 13)
    if r == c:
        fam, what = [k * 14 for k in range(13)], "Paaren"
    else:
        s, h = c > r, min(r, c)
        fam = [h * 13 + k if s else k * 13 + h for k in range(h + 1, 13)]
        what = f"{'suited' if s else 'offsuit'} Händen mit {ONE[DESC[h]]} als hoher Karte"
    names = {v: k for k, v in CLASS_INDEX.items()}
    runs: list[list[str]] = []
    prev = False
    for k in fam:
        if reach[k] < .05:
            continue
        on = play[k] >= .5
        if on:
            if prev:
                runs[-1].append(names[k])
            else:
                runs.append([names[k]])
        prev = on
    return what, spell(runs, names, [k for k in fam if reach[k] >= .05]), any(runs)


def matchup(hole, cls_reach: list) -> tuple[float, float, list[str]]:
    """Anteil der gegnerischen Hände, die uns dominieren, Anteil, den wir dominieren, und Beispiele für die besseren."""
    h, l = max(c >> 2 for c in hole), min(c >> 2 for c in hole)
    names = {v: k for k, v in CLASS_INDEX.items()}
    up = down = tot = 0.0
    ex: dict[str, float] = {}
    for i, (a, b) in enumerate(COMBOS):
        w = cls_reach[CLASS[i]]
        if w <= 0 or a in hole or b in hole:
            continue
        x, y = b >> 2, a >> 2
        tot += w
        if x == y:
            bad, good = (x > h) if h == l else (x >= h or x == l), h == l and x < h
        elif h == l:
            bad, good = False, x <= h
        else:
            bad = (x == h and y > l) or y == h or (y == l and x > h)
            good = (x == h and y < l) or x == l or (y == l and x < h)
        if bad:
            up += w
            n = names[CLASS[i]]
            ex[n[:2]] = ex.get(n[:2], 0) + w
        elif good:
            down += w
    top = sorted(sorted(ex, key=lambda k: -ex[k])[:4], key=lambda n: (RANKS.index(n[0]) + RANKS.index(n[1])) * -1)
    return up / (tot or 1), down / (tot or 1), top


def preflop(d: dict, hole, me: dict, best: dict, behind: int) -> list[str]:
    x, out = d["detail"], []
    A, S, t, spot, given = x["actions"], x["strat"], best["t"], d["spot"], me["t"]
    k = x["cls"]
    fold = [i for i, a in enumerate(A) if a["t"] == "f"]
    cont = [1 - sum(S[i][c] for i in fold) for c in range(169)] if fold else [1.0] * 169
    rais = [sum(S[i][c] for i, a in enumerate(A) if a["t"] == "b") for c in range(169)]
    opp = x["opp"][0] if x.get("opp") else None
    first = spot == "rfi"
    who = f"{'ein Spieler' if behind == 1 else f'{behind} Spieler'} hinter dir"
    up = down = 0.0
    if opp and not first:
        up, down, top = matchup(hole, opp["reach"])
        if t == "f" and up >= .15:
            out.append(f"{opp['pos']} hat hier {of10(up)} eine Hand, die deine dominiert oder schon ein höheres Paar ist, zum Beispiel {listing(top)}. Triffst du dann dein Paar, verlierst du oft einen großen Pot.")
        elif t == "f":
            out.append(f"Deine Hand trifft den Flop selten so gut, dass du gegen die starke Range von {opp['pos']} weiterspielen kannst.")
        elif t == "b" and down > up:
            out.append(f"Du bist hier oft vorn: {opp['pos']} hat viele schlechtere Hände, die noch mitgehen können. Mit dem Raise zahlen sie jetzt mehr.")
        elif t == "b":
            hi = RANKS[max(c >> 2 for c in hole)]
            out.append(("Der Raise ist hier eher ein Bluff. " + (f"Dein {ONE[hi]} macht seine stärksten Hände seltener, " if hi == "A" else f"Deine Karte {ONE[hi]} macht einige seiner starken Hände seltener, ") if hi in "AKQ" else "Der Raise lebt hier davon, ") + f"{'und oft foldet er sofort' if hi in 'AKQ' else 'dass er oft sofort foldet'}.")
        elif t == "c":
            out.append(f"Deine Hand ist gut genug für den Flop, aber gegen {opp['pos']} nicht stark genug, um den Pot jetzt groß zu machen.")
    if first and t == "f":
        out.append(f"Es {'sitzt' if behind == 1 else 'sitzen'} noch {who}. Dass einer davon eine bessere Hand hat, kommt für diese Karten zu oft vor.")
    if first and t == "b":
        out.append(f"Mit einem Raise kannst du die Blinds sofort gewinnen, denn es {'sitzt' if behind == 1 else 'sitzen'} nur noch {who}." if behind <= 3 else f"Die Hand ist stark genug, obwohl noch {who} sitzen.")
        if given == "c":
            out.append("Ein Limp gewinnt den Pot nie sofort. Außerdem kommen die Blinds billig mit, und du spielst öfter gegen mehrere Gegner.")
    if t == "c" and first:
        out.append("Die Hand ist zu gut zum Folden, für einen Raise reicht sie aber nicht ganz.")
    if t == "x":
        out.append("Check kostet nichts, und du siehst den Flop umsonst. Wer schon gelimpt hat, geht einen Raise oft mit, dann spielst du einen großen Pot mit einer mittelmäßigen Hand.")
    need = d["call"] / max(d["pot"] + d["call"], .01)
    if t == "c" and 0 < need < .35:
        out.append(f"Der Preis ist gut: {bbs(d['call'])} für einen Pot von {bbs(d['pot'])}." + (" Im Big Blind hast du schon bezahlt, darum lohnen sich mehr Hände." if d["pos"] == "BB" else ""))
    if t == "c" and given == "b":
        out.append("Nach einem Raise bleiben vor allem bessere Hände im Pot, die schlechteren folden. Mit dem Call behältst du sie dabei.")
    if t == "f" and given == "c" and opp and d["pos"] != "BB" and ORDER.index(d["pos"]) < ORDER.index(opp["pos"]):
        out.append(f"Außerdem müsstest du nach dem Flop immer vor {opp['pos']} handeln.")
    raising = given == "b" and t != "f" or t == "b" and given != "f"
    play = rais if raising else cont
    what, lst, some = family(k, x["reach"], play)
    verb = "erhöht" if raising else "eröffnet" if first else "spielt"
    if (t in "fcx" and raising or t == "f") and play[k] < .5 or t != "f" and not (raising and t in "cx") and play[k] >= .5:
        only = "nur " if t == "f" or raising and t in "cx" else ""
        if lst or not some and play[k] < .5:
            out.append(f"Von den {what} {verb} der Solver hier {only + lst if lst else 'keine'}.")
    return out


# ---------------------------------------------------------------- Postflop
def field(hole, board, opp: list[dict]) -> dict:
    """Range der Gegner aufgeteilt in besser, gleich und schlechter als die eigene Hand, jeweils nach Art des Blatts."""
    mine = score([*hole, *board])
    dead = {*hole, *board}
    better: dict[str, float] = {}
    worse: dict[str, float] = {}
    tot = up = down = pair = 0.0
    for o in opp:
        sm = sum(o["reach"]) or 1
        for i, w in zip(o["combos"], o["reach"]):
            c = COMBOS[i]
            if w <= 0 or c[0] in dead or c[1] in dead:
                continue
            w /= sm
            s = score([*c, *board])
            k = bucket(c, board, s)
            tot += w
            pair += w * (k > 0)
            if s == mine:
                continue
            if k == 0:
                fd, st = draws(c, board)
                n = "Draws" if fd or st > 1 else "Hände ohne Paar"
            else:
                n = BUCKET[k]
            if s > mine:
                up += w
                n = {"Paare": "bessere Paare", "Hände ohne Paar": "höhere Karten"}.get(n, n)
                better[n] = better.get(n, 0) + w
            else:
                down += w
                n = {"Paare": "schlechtere Paare"}.get(n, n)
                worse[n] = worse.get(n, 0) + w
    tot = tot or 1
    top = lambda x, base: [k for k, v in sorted(x.items(), key=lambda q: -q[1]) if v >= .12 * (base or 1)][:3]
    return dict(up=up / tot, down=down / tot, pair=pair / tot, better=top(better, up), worse=top(worse, down),
                draws=worse.get("Draws", 0) / tot, pays=sum(v for k, v in worse.items() if k != "Hände ohne Paar") / tot)


def postflop(d: dict, hole, me: dict, best: dict) -> list[str]:
    x, out = d["detail"], []
    board = [card(c) for c in x["board"]]
    F = field(hole, board, x["opp"])
    A, t, given, river, facing = x["actions"], best["t"], me["t"], d["street"] == 3, d["call"] > 0
    eq = x.get("equity", F["down"])
    fd, st = draws(hole, board)
    draw = fd or st > 1
    k = bucket(hole, board)
    many = x.get("meta", {}).get("players", 2) > 2
    er, hat = ("die Gegner", "haben") if many else ("der Gegner", "hat")
    out.append(f"Du hast {own_hand(hole, board)}.")
    beat = f"Das schlagen in seiner Range vor allem {listing(F['better'])}." if F["better"] and not many else f"Davor liegen bei den Gegnern vor allem {listing(F['better'])}." if F["better"] else ""
    weak = f"Schlechter sind bei ihm vor allem {listing(F['worse'])}." if F["worse"] and not many else f"Schlechter sind bei den Gegnern vor allem {listing(F['worse'])}." if F["worse"] else ""
    more = not river and d["behind"] > d["call"] + .5
    need = d["call"] / max(d["pot"] + d["call"] - d.get("rake", 0), .01) if facing else 0
    if t in "fc" and facing:
        n, e = compare(need, eq)
        if t == "f":
            if beat:
                out.append(beat)
            if eq < need:
                out.append(f"Für diesen Preis musst du {n} Mal gewinnen, du " + ("gewinnst aber fast nie." if eq < .02 else f"schaffst aber nur {e}."))
            else:
                out.append("Der Preis allein würde reichen. Aber es kommt noch mehr Geld in den Pot, und dabei bist du mit dieser Hand im Nachteil.")
            if not river and not draw and k <= 1:
                out.append("Verbessern kann sich deine Hand kaum, denn du hast keinen starken Draw.")
            if given == "b":
                out.append("Ein Raise ändert das nicht: Schlechtere Hände folden, bessere gehen mit.")
        else:
            if weak:
                out.append(weak)
            if eq >= need:
                out.append(f"Für diesen Preis musst du nur {n} Mal gewinnen, du " + ("gewinnst aber fast immer." if eq > .95 else f"schaffst {e}."))
            elif more:
                out.append("Der Preis allein reicht knapp nicht. " + ("Triffst du deinen Draw, gewinnst du aber noch weitere Einsätze." if draw or st else "Auf den nächsten Straßen kannst du aber noch genug dazugewinnen."))
            if given == "b":
                out.append("Nach einem Raise folden die schlechteren Hände" + (f", und {listing(F['better'])} bleiben." if F["better"] else ".") + " Mit dem Call behältst du die schlechteren im Pot, und sie können weiter bluffen." if not river else " Ein Raise bringt am River nichts: Schlechteres foldet, Besseres callt.")
    elif t == "b":
        value = F["down"] >= .55 and eq >= .5
        if value:
            out.append(f"Damit liegst du {of10(F['down'])} vorn. " + weak)
            if given in "xc":
                miss = f"Mit {'Call' if facing else 'Check'} verdienst du daran weniger" if F["pays"] >= .2 else f"Mit {'Call' if facing else 'Check'} lässt du Geld liegen"
                out.append(miss + (", und Draws bekommen eine billige Karte." if not river and F["draws"] >= .12 else "."))
        elif draw or (st and not river):
            out.append("Das ist ein Semibluff: Foldet er, gewinnst du sofort. Callt er, kannst du noch treffen." if not many else "Das ist ein Semibluff: Folden alle, gewinnst du sofort. Callt einer, kannst du noch treffen.")
        elif F["up"] >= .5 and k <= 1:
            out.append(f"Ohne Einsatz gewinnst du den Pot nur selten, denn {er} {hat} {of10(F['up'])} etwas Besseres. " + ("Mit dem Einsatz können bessere Hände folden." if k else "Als Bluff kannst du auch bessere Hände zum Folden bringen."))
        else:
            out.append("Deine Hand ist ungefähr gleichauf. Mit einem Einsatz gewinnst du den Pot oft sofort. Sonst kann die nächste Karte dem Gegner umsonst helfen." if not river else "Deine Hand ist ungefähr gleichauf. Mit dem Einsatz bekommst du noch etwas Geld von schlechteren Händen.")
        if given == "f":
            out.append("Folden gibt einen Pot auf, von dem dir ein guter Teil zusteht.")
        if given == "b" and me is not best:
            big = best["to"] > me["to"]
            out.append(("Setzen ist richtig, nur größer: Die Hände, die mitgehen, zahlen dann mehr." if value else "Setzen ist richtig, nur größer: Mehr Druck bringt mehr bessere Hände zum Folden.") if big else
                       ("Setzen ist richtig, nur kleiner: So gehen auch schwächere Hände noch mit." if value else "Setzen ist richtig, nur kleiner: Dann riskierst du weniger, und bessere Hände folden trotzdem oft."))
    elif t == "x":
        chk = next((a["range"] for a in A if a["t"] == "x"), 0)
        if eq >= .65:
            out.append(f"Die Hand ist stark, trotzdem ist Check besser. " + (weak + " Davon zahlt kaum etwas einen Einsatz, aber manches blufft nach einem Check." if F["pays"] < .3 and weak else "Nach dem Check setzt der Gegner oft selbst, und deine Checks bleiben nicht immer schwach." if not many else "Nach dem Check setzt oft ein Gegner selbst."))
        elif eq >= .4:
            out.append(" ".join(q for q in ("Das ist eine mittelstarke Hand. Setzt du, folden meist die schlechteren Hände.", f"Es bleiben vor allem {listing(F['better'])}." if F["better"] else "") if q))
            out.append("Mit Check bleibt der Pot klein, und du kommst öfter günstig zum Showdown.")
        else:
            out.append((f"Als Bluff lohnt sich die Hand hier nicht: {er[0].upper() + er[1:]} {hat} {of10(F['pair'])} mindestens ein Paar und {'folden' if many else 'foldet'} zu selten." if F["pair"] >= .5 else "Du liegst meist hinten, und der Solver nimmt hier andere Hände zum Bluffen.") + (" Der Check lässt dich umsonst die nächste Karte sehen." if not river else ""))
        if chk >= .6:
            out.append("Check ist hier mit den meisten deiner Hände der normale Zug.")
    return out


def why(d: dict, cards: str, i: int, best: dict, players: list[dict] = (), wrong: bool = True) -> dict:
    """Erklärung zur Antwort i. Ohne Fehler nur die Gründe für die beste Aktion."""
    A = d["detail"]["actions"]
    me = A[i] if wrong else best
    hole = [card(c) for c in cards.split()]
    if d["street"]:
        strong = d["detail"].get("equity", 1) >= .5
    else:
        o = d["detail"].get("opp")
        strong = True
        if o:
            up, down, _ = matchup(hole, o[0]["reach"])
            strong = down > up
    if d["street"] == 0:
        names = [p["pos"] for p in players]
        seat = lambda p: 9 if p == "BB" else 8 if p == "SB" else 7 if p == "BTN" else ORDER.index(p) - 1
        text = preflop(d, hole, me, best, sum(seat(p) > seat(d["pos"]) for p in names))
    else:
        text = postflop(d, hole, me, best)
    if fr := fragile(d):
        text.append(stats.fragile_text(d, *fr))
    return {"head": head(me, best, d) if wrong else "", "text": [t.strip() for t in text if t.strip()], "rule": rule(me, best, d, strong) if wrong else ""}
