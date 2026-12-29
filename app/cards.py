"""Karten, Kombos und die 169 Starthandklassen. Gleiche Nummerierung wie in der Engine."""
from __future__ import annotations

RANKS = "23456789TJQKA"
SUITS = "cdhs"
DESC = RANKS[::-1]


def card(s: str) -> int:
    return RANKS.index(s[0]) * 4 + SUITS.index(s[1])


def card_str(c: int) -> str:
    return RANKS[c >> 2] + SUITS[c & 3]


def combo(a: int, b: int) -> int:
    if a > b:
        a, b = b, a
    return b * (b - 1) // 2 + a


def _class_of(a: int, b: int) -> int:
    hi, lo = max(a >> 2, b >> 2), min(a >> 2, b >> 2)
    r, c = 12 - hi, 12 - lo
    return r * 13 + c if (a & 3) == (b & 3) else c * 13 + r


COMBOS = [(a, b) for b in range(1, 52) for a in range(b)]
CLASS = [_class_of(a, b) for a, b in COMBOS]


def class_name(k: int) -> str:
    r, c = divmod(k, 13)
    if r == c:
        return DESC[r] * 2
    return DESC[r] + DESC[c] + "s" if c > r else DESC[c] + DESC[r] + "o"


CLASS_NAMES = [class_name(k) for k in range(169)]
CLASS_INDEX = {n: i for i, n in enumerate(CLASS_NAMES)}
CLASS_COMBOS = [6 if k // 13 == k % 13 else 4 if k % 13 > k // 13 else 12 for k in range(169)]


def expand(cls: list[float]) -> list[float]:
    """169 Klassengewichte auf 1326 Kombos verteilen."""
    return [cls[k] for k in CLASS]


def percent(cls: list[float]) -> float:
    return sum(w * n for w, n in zip(cls, CLASS_COMBOS)) / 1326 * 100


def parse_range(text: str) -> list[float]:
    """Liest z. B. 'AA-TT, AKs, KTs+, 65s:0.5, A5s-A2s, AhKh' und liefert 1326 Gewichte."""
    out = [0.0] * 1326
    for tok in text.replace(";", ",").replace(" ", ",").split(","):
        tok = tok.strip()
        if not tok:
            continue
        w = 1.0
        if ":" in tok:
            tok, ws = tok.split(":", 1)
            w = float(ws.replace("%", "")) / (100 if "%" in ws else 1)
        if not 0 <= w <= 1:
            raise ValueError(f"Gewicht außerhalb 0 bis 1: {tok}")
        if tok.lower() in ("random", "any2", "100%"):
            out = [w] * 1326
            continue
        if len(tok) == 4 and tok[1] in SUITS and tok[3] in SUITS:
            a, b = card(tok[:2]), card(tok[2:])
            if a == b:
                raise ValueError(f"Doppelte Karte: {tok}")
            out[combo(a, b)] = w
            continue
        ks = _classes(tok)
        for i, k in enumerate(CLASS):
            if k in ks:
                out[i] = w
    return out


def _norm(t: str) -> tuple[int, int, str]:
    t = t[:2].upper() + t[2:].lower()
    if len(t) < 2 or t[0] not in DESC or t[1] not in DESC or t[2:] not in ("", "s", "o"):
        raise ValueError(f"Unbekannte Hand: {t}")
    a, b = sorted((DESC.index(t[0]), DESC.index(t[1])))
    return a, b, t[2:]


def _k(a: int, b: int, s: str) -> set[int]:
    if a == b:
        return {a * 14}
    r = set()
    if s != "o":
        r.add(a * 13 + b)
    if s != "s":
        r.add(b * 13 + a)
    return r


def _classes(tok: str) -> set[int]:
    if tok.endswith("+"):
        a, b, s = _norm(tok[:-1])
        if a == b:
            return {i * 14 for i in range(a + 1)}
        return set().union(*(_k(a, x, s) for x in range(a + 1, b + 1)))
    if "-" in tok:
        x, y = tok.split("-", 1)
        a, b, s = _norm(x)
        c, d, s2 = _norm(y)
        if s != s2:
            raise ValueError(f"Bereich gemischt: {tok}")
        if a == b and c == d:
            return {i * 14 for i in range(min(a, c), max(a, c) + 1)}
        if a == c:
            return set().union(*(_k(a, i, s) for i in range(min(b, d), max(b, d) + 1)))
        if b - a == d - c:
            g = b - a
            return set().union(*(_k(i, i + g, s) for i in range(min(a, c), max(a, c) + 1)))
        raise ValueError(f"Bereich nicht lesbar: {tok}")
    a, b, s = _norm(tok)
    return _k(a, b, s)
