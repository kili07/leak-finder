"""Startet Leak Finder: ein Prozess, eine Adresse, dann der Browser.

Der Port wird zuerst belegt, danach erst der Rechenkern gebaut und die Datenbank geöffnet.
So zeigt der Browser gleich etwas an, und ein zweiter Doppelklick findet das laufende Programm.
"""
from __future__ import annotations

import argparse
import http.client
import json
import logging
import signal
import sys
import threading
import webbrowser

from . import engine
from .engine import EngineError
from .paths import data_dir
from .server import App, Handler, Server

log = logging.getLogger("start")
FIRST_PORT = 8790      # zuerst versucht, damit die Adresse und die Spracheinstellung im Browser gleich bleiben
TRIES = 20


def url(port: int) -> str:
    return f"http://localhost:{port}"


def answers(port: int) -> bool:
    """Ob dort ein Leak Finder läuft und nicht ein anderes Programm."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        c.request("GET", "/api/health")
        r = c.getresponse()
        return r.status == 200 and json.loads(r.read()).get("app") == "leakfinder"
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        return False
    finally:
        c.close()


def running() -> int | None:
    """Port eines Leak Finder, den dieser Nutzer schon gestartet hat."""
    try:
        port = int(json.loads((data_dir() / "laufend.json").read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return port if answers(port) else None


def open_server(first: int) -> Server:
    for port in [*range(first, first + TRIES), 0]:      # 0: irgendein freier
        try:
            return Server(port)
        except (OSError, OverflowError):
            pass
    raise OSError("Auf diesem Rechner ist kein Port frei.")


def open_browser(port: int) -> None:
    try:
        ok = webbrowser.open(url(port))
    except webbrowser.Error:
        ok = False
    if not ok:
        print(f"Kein Browser gefunden. Öffne diese Adresse selbst: {url(port)}", flush=True)


def prepare(port: int) -> None:
    d = data_dir()
    logging.basicConfig(filename=d / "leakfinder.log", filemode="w", encoding="utf-8", level=logging.INFO, force=True,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    (d / "laufend.json").write_text(json.dumps({"port": port}), encoding="utf-8")
    engine.build()
    app = App()
    app.worker.start()
    Handler.app = app


def serve(srv: Server, browser: bool) -> int:
    done = threading.Event()
    Handler.app, Handler.problem, Handler.stop = None, None, staticmethod(done.set)
    Handler.told.clear()
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: done.set())
    port = srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"Leak Finder läuft auf {url(port)}\nBeenden: Knopf oben rechts oder Strg+C", flush=True)
    if browser:
        open_browser(port)

    def work() -> None:
        try:
            prepare(port)
        except EngineError as e:
            Handler.problem = str(e)
        except Exception as e:
            log.exception("Start")
            Handler.problem = f"Unerwarteter Fehler: {type(e).__name__}: {e}"
        if Handler.problem:
            log.error("Start: %s", Handler.problem)
            print(Handler.problem, file=sys.stderr, flush=True)
            if browser:
                Handler.told.wait(15)      # erst enden, wenn die Seite den Grund zeigt
            done.set()

    threading.Thread(target=work, daemon=True).start()
    try:
        while not done.wait(.5):           # ohne Zeitgrenze käme Strg+C unter Windows nicht durch
            pass
    finally:
        srv.shutdown()
        srv.server_close()
        if Handler.app:
            Handler.app.close()
        engine.stop_all()
        if Handler.app:
            Handler.app.worker.join(10)    # eine begonnene Hand bleibt offen und läuft beim nächsten Start weiter
            Handler.app.db.close()
        try:
            (data_dir() / "laufend.json").unlink(missing_ok=True)
        except OSError:
            pass
    return 1 if Handler.problem else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="leakfinder", description="Startet Leak Finder und öffnet ihn im Browser.")
    p.add_argument("--no-browser", action="store_true", help="keinen Browser öffnen")
    p.add_argument("--port", type=int, default=FIRST_PORT, help="erster Port, der versucht wird")
    for f in (sys.stdout, sys.stderr):
        if f:                              # fehlt in einem Fensterprogramm unter Windows
            f.reconfigure(errors="replace")
    o = p.parse_args(argv)
    if port := running():
        print(f"Leak Finder läuft schon auf {url(port)}")
        if not o.no_browser:
            open_browser(port)
        return 0
    try:
        srv = open_server(o.port)
    except OSError as e:
        print(e, file=sys.stderr)
        return 1
    return serve(srv, not o.no_browser)
