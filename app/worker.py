"""Warteschlange: rechnet importierte Hände im Hintergrund durch."""
from __future__ import annotations

import logging
import threading
import time

from . import analyze as A
from .db import DB, unpack
from .engine import Engine, EngineDied, EngineError

log = logging.getLogger("worker")
DONE, FAILED = 2, -1


class Worker(threading.Thread):
    def __init__(self, db: DB):
        super().__init__(daemon=True)
        self.db = db
        self.wake = threading.Event()
        self.stop_ = False
        self.now: dict = {}
        self.engine: Engine | None = None
        self.hold = threading.Lock()      # wird vom Solver-Reiter belegt, damit nie zwei große Bäume im Speicher liegen
        self.times: list[float] = []
        self.died: dict[str, int] = {}    # Abstürze des Rechenkerns je Hand
        self.cut = False                  # laufende Hand abbrechen, sie bleibt offen

    def new_engine(self) -> Engine:
        return Engine(threads=self.db.settings()["threads"] or None, nice=10)

    def run(self) -> None:
        while not self.stop_:
            if self.cut or self.db.settings()["paused"]:
                self.idle()
                continue
            # Zufällig: So steht jeder Zwischenstand für alle Hände, auch wenn erst ein Teil berechnet ist
            r = self.db.q("select id,data from hands where id=(select id from hands where status=0 order by random() limit 1)")
            if not r:
                self.idle()
                continue
            with self.hold:
                if self.cut:
                    continue
                self.one(r[0]["id"], unpack(r[0]["data"]))
        if self.engine:
            self.engine.close()

    def idle(self) -> None:
        self.now = {}
        if self.engine:
            self.engine.close()          # Speicher freigeben, solange nichts zu tun ist
            self.engine = None
        self.wake.wait(1 if self.cut else 5)
        self.wake.clear()

    def one(self, hid: str, h: dict) -> None:
        self.engine = self.engine or self.new_engine()
        t = time.time()
        self.now = {"id": hid, "step": "Preflop", "since": t}
        decs, note, ev, status = [], None, None, DONE
        sv = A.Solver(self.engine, self.db)
        try:
            rake = A.rake_for(h, self.db.settings())
            c = A.allin_ev(h, self.engine)
            ev = c / h["bb"] if c is not None else None
            S, decs = A.walk_preflop(h, sv, rake)
            if not S["folded"][S["hero"]]:
                post, note = A.walk_postflop(h, S, sv, rake, lambda s: self.now.update(step=s))
                decs += post
        except EngineError as e:
            if self.stop_ or self.cut:
                return
            if isinstance(e, EngineDied):
                self.died[hid] = self.died.get(hid, 0) + 1
                if self.died[hid] < 3:
                    log.warning("Hand %s: Rechenkern beendet, neuer Versuch", hid)
                    return               # Hand bleibt offen
            log.warning("Hand %s: %s", hid, e)
            note = str(e)
            status = DONE if decs else FAILED
        except Exception as e:  # eine Hand darf die Warteschlange nicht anhalten
            log.exception("Hand %s", hid)
            note, status = f"{type(e).__name__}: {e}", FAILED
        if self.cut or self.stop_:
            return
        decs = [d for d in decs if len(d["detail"]["actions"]) > 1]
        for d in decs:
            A.grade(d)
        self.db.save_result(hid, decs, note, ev, status, sv.ver)
        self.times = (self.times + [time.time() - t])[-200:]

    def preempt(self) -> None:
        self.cut = True
        if self.engine:
            self.engine.kill()

    def release(self) -> None:
        self.cut = False
        self.wake.set()

    def close(self) -> None:
        self.stop_ = True
        self.wake.set()
        if self.engine:
            self.engine.kill()
