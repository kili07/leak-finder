"""Startprogramm, Beenden und Übernahme der alten Datenbank. Arbeitet nur in eigenen Ordnern."""
import http.client
import json
import logging
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("LEAKFINDER_DATA_DIR", TMP.name)

from app import db, launcher, paths  # noqa: E402
from app.engine import EngineError  # noqa: E402
from app.server import Handler, Server  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def ask(port, method="GET", path="/", **head):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        c.request(method, path, b"" if method == "POST" else None, {k.replace("_", "-"): v for k, v in head.items()})
        r = c.getresponse()
        return r.status, r.read().decode()
    finally:
        c.close()


def until(check, sec=90):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        if x := check():
            return x
        time.sleep(.05)
    raise AssertionError("Zeit abgelaufen")


class TakeOver(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.old, self.new = Path(self.t.name, "alt ä.db"), Path(self.t.name, "neu.db")

    def fill(self, p, v):
        with closing(sqlite3.connect(p)) as c:
            c.execute("create table t(v)")
            c.execute("insert into t values(?)", (v,))
            c.commit()

    def read(self, p):
        with closing(sqlite3.connect(p)) as c:
            return c.execute("select v from t").fetchall()

    def test_copies_once_and_leaves_the_old_file(self):
        self.fill(self.old, "alt")
        before = self.old.read_bytes()
        self.assertTrue(db.take_over(self.old, self.new))
        self.assertEqual((self.read(self.new), self.old.read_bytes()), ([("alt",)], before))
        with closing(sqlite3.connect(self.new)) as c:
            c.execute("update t set v='neu'")
            c.commit()
        self.assertFalse(db.take_over(self.old, self.new))
        self.assertEqual(self.read(self.new), [("neu",)])
        self.assertEqual(sorted(p.name for p in Path(self.t.name).iterdir()), ["alt ä.db", "neu.db"])

    def test_includes_what_is_still_in_the_wal(self):
        with closing(sqlite3.connect(self.old)) as c:
            c.execute("pragma journal_mode=wal")
            c.execute("create table t(v)")
            c.execute("insert into t values('offen')")
            c.commit()
            self.assertTrue(db.take_over(self.old, self.new))
        self.assertEqual(self.read(self.new), [("offen",)])

    def test_never_overwrites_a_database_that_appears_meanwhile(self):
        self.fill(self.old, "alt")
        self.fill(self.new, "schon da")
        with mock.patch.object(Path, "exists", return_value=False):
            self.assertFalse(db.take_over(self.old, self.new))
        self.assertEqual(self.read(self.new), [("schon da",)])

    def test_broken_file_is_an_error_and_not_an_empty_start(self):
        self.old.write_bytes(b"keine Datenbank" * 100)
        with self.assertRaises(sqlite3.DatabaseError):
            db.take_over(self.old, self.new)
        self.assertEqual([p.name for p in Path(self.t.name).iterdir()], ["alt ä.db"])

    def test_chosen_folder_starts_empty(self):
        self.fill(self.old, "alt")
        with mock.patch.dict(os.environ, {"LEAKFINDER_DATA_DIR": self.t.name}), mock.patch.object(db, "OLD_DB", self.old):
            self.assertFalse(db.default_db().exists())


class Folder(unittest.TestCase):
    def test_every_system_has_its_place(self):
        with tempfile.TemporaryDirectory() as t:
            env = {"HOME": t, "USERPROFILE": t, "LOCALAPPDATA": t + "/lokal", "XDG_DATA_HOME": t + "/xdg"}
            for system, want in (("win32", "lokal/LeakFinder"), ("darwin", "Library/Application Support/LeakFinder"), ("linux", "xdg/LeakFinder")):
                with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", system):
                    d = paths.data_dir()
                self.assertEqual(d, Path(t) / want)
                self.assertTrue(d.is_dir())


class Start(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.env = {**os.environ, "LEAKFINDER_DATA_DIR": self.t.name}
        self.env.pop("GP_DB", None)

    def start(self, *args):
        p = subprocess.Popen([sys.executable, str(ROOT / "start.py"), "--no-browser", *args], env=self.env, cwd=self.t.name,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def port(self):
        f = Path(self.t.name, "laufend.json")
        port = until(lambda: f.is_file() and f.read_text() and json.loads(f.read_text())["port"])
        until(lambda: json.loads(ask(port, path="/api/health")[1])["bereit"])
        return port

    def test_starts_beside_a_taken_port_and_quits_only_on_request(self):
        with Server(0) as other:
            p = self.start("--port", str(other.server_port))
            port = self.port()
            self.assertNotEqual(port, other.server_port)
            self.assertIn('id="quit"', ask(port)[1])
            self.assertTrue(Path(self.t.name, "leakfinder.db").is_file())
            again = self.start()
            self.assertEqual(again.wait(20), 0)      # findet das laufende Programm und endet
            for head in ({}, {"X_LeakFinder": "quit", "Origin": "http://boese.example"}, {"X_LeakFinder": "quit", "Origin": "null"},
                         {"X_LeakFinder": "quit", "Host": "boese.example"}):
                self.assertEqual(ask(port, "POST", "/api/quit", **head)[0], 403, head)
            self.assertNotIn(ask(port, "OPTIONS", "/api/quit", Origin="http://boese.example")[0], (200, 204))
            self.assertNotEqual(ask(port, path="/api/quit")[0], 200)
            self.assertIsNone(p.poll())
            self.assertEqual(ask(port, "POST", "/api/quit", X_LeakFinder="quit")[0], 200)
            self.assertEqual(p.wait(20), 0)
        self.assertEqual(sorted(p.name for p in Path(self.t.name).iterdir()), ["leakfinder.db", "leakfinder.log"])

    @unittest.skipIf(os.name == "nt", "Windows kennt SIGTERM nicht")
    def test_quitting_stops_the_engine_and_keeps_the_hand_open(self):
        from test_app import HU
        with mock.patch.dict(os.environ, self.env, clear=True):
            d = db.DB(Path(self.t.name, "leakfinder.db"))
        from app.parser import parse_text
        d.add_hand(*parse_text(HU)[0][0])
        d.close()
        p = self.start("--port", "0")
        port = self.port()
        kids = until(lambda: subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.split())
        self.assertTrue(json.loads(ask(port, path="/api/state")[1])["offen"])
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(20), 0)
        for k in kids:
            with self.assertRaises(ProcessLookupError):
                os.kill(int(k), 0)
        with closing(sqlite3.connect(Path(self.t.name, "leakfinder.db"))) as c:
            self.assertEqual(c.execute("select status from hands").fetchall(), [(0,)])


class Waiting(unittest.TestCase):
    def test_page_while_building_and_after_a_failure(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"LEAKFINDER_DATA_DIR": t}):
            go, code, srv = threading.Event(), [], Server(0)

            def build():
                go.wait(20)
                raise EngineError("Kein <Compiler> gefunden.")
            with mock.patch.object(launcher.engine, "build", build), mock.patch.object(launcher.engine, "stop_all"), \
                    mock.patch.object(launcher, "open_browser"), mock.patch.object(launcher.signal, "signal"):
                th = threading.Thread(target=lambda: code.append(launcher.serve(srv, True)))
                th.start()
                port = srv.server_port
                self.assertTrue(until(lambda: launcher.answers(port)))
                s, page = ask(port)
                self.assertIn("wird vorbereitet", page)
                self.assertEqual(ask(port, path="/style.css")[0], 200)
                self.assertEqual(ask(port, path="/api/state")[0], 503)
                go.set()
                page = until(lambda: "startet nicht" in (x := ask(port)[1]) and x)
                self.assertIn("Kein &lt;Compiler&gt; gefunden.", page)
                th.join(20)
            self.assertEqual(code, [1])
            logging.basicConfig(force=True)      # Protokoll schließen, Windows löscht keine offenen Dateien
            Handler.app = Handler.problem = None


if __name__ == "__main__":
    unittest.main()
