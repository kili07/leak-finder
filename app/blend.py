"""Tabelle tables/realization.txt aus Startwerten und Messung bauen.

Startwerte (prior) setzen das Niveau, die Messung (tables/realization-gemessen.txt,
app/calibrate.py) die Form: welche Hände mehr oder weniger als ihre Equity gewinnen.
Weil je Situation nur wenige Flops gemessen sind, wird die Form über Handmerkmale
geglättet und nur anteilig übernommen.
Aufruf: python3 -m app.blend
"""
import json
import math

from .calibrate import feats, ridge
from .cards import CLASS_COMBOS
from .paths import TABLES

SHAPE = 0.5                  # Anteil der gemessenen Form
LEVEL = (0.0, 0.7, 0.4)      # Anteil des gemessenen Niveaus: Single-Raised, 3-Bet, 4-Bet


def prior(ip: int, ag: int, h: int) -> float:
    r, c = divmod(h, 13)
    hi, lo, su = 12 - min(r, c), 12 - max(r, c), c > r
    x = (1.0 if ip else 0.82) + (0.05 if ag else 0)
    if r == c:
        return x + (0.12 if hi >= 8 else -0.02)
    x += 0.10 if su else -0.04
    gap = hi - lo
    if gap <= 2:
        x += 0.04
    if gap >= 5 and hi < 12:
        x -= 0.08
    if hi + lo >= 19:
        x += 0.05
    if lo < 6 and not su:
        x -= 0.10
    return x


def playable(h: int) -> bool:
    """Bezugsmenge für das Niveau: Hände, die in echten Ranges vorkommen."""
    r, c = divmod(h, 13)
    hi, lo = 12 - min(r, c), 12 - max(r, c)
    return r == c or (c > r and (hi >= 11 or hi - lo <= 4)) or (c < r and hi + lo >= 17)


def table(shape: float = SHAPE, level: tuple = LEVEL) -> list[list[float]]:
    rows = [list(map(float, z.split())) for z in (TABLES / "realization-gemessen.txt").read_text().splitlines()]
    out = []
    wt = [CLASS_COMBOS[h] * playable(h) for h in range(169)]
    X = [feats(h) for h in range(169)]
    for i, row in enumerate(rows):
        typ, ip, ag = i // 4, i // 2 % 2, i % 2
        lr = [math.log(row[h] / prior(ip, ag, h)) for h in range(169)]
        b = ridge(X, lr, [w + .3 for w in wt], .5)
        smooth = [.75 * sum(p * q for p, q in zip(b, X[h])) + .25 * lr[h] for h in range(169)]
        m = sum(a * w for a, w in zip(smooth, wt)) / sum(wt)
        out.append([min(1.45, max(.45, prior(ip, ag, h) * math.exp(shape * (smooth[h] - m) + level[typ] * m)))
                    for h in range(169)])
    return out


def main() -> None:
    (TABLES / "realization.txt").write_text("\n".join(" ".join(f"{x:.4f}" for x in r) for r in table()) + "\n", newline="\n")
    (TABLES / "realization.json").write_text(json.dumps({"form": SHAPE, "niveau": LEVEL}))


if __name__ == "__main__":
    main()
