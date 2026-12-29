"""Verbindung zum Rechenkern in C++: ein Prozess, eine JSON-Zeile je Befehl.

Baut den Kern auch, mit den gleichen Schaltern auf jedem System: python3 -m app.engine
Mit "test" dahinter laufen die Prüfungen aus engine/tests.cpp.
"""
from __future__ import annotations

import functools
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from .paths import ENGINE, PACKED, TABLES

WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
EXE = ".exe" if WIN else ""
BIN = ENGINE / f"solver{EXE}"              # läuft auf jedem Rechner
BIN_V3 = ENGINE / f"solver-v3{EXE}"        # für Prozessoren mit AVX2 und FMA
NO_V3 = ENGINE / "solver-v3.log"           # warum es BIN_V3 hier nicht gibt
X86 = platform.machine().lower() in ("x86_64", "amd64")
log = logging.getLogger("engine")

# Die zweite Fassung ist nicht wegen des Tempos da (etwa 7 %). FMA rundet anders, und bei selten
# gespielten Zügen schaukelt sich das auf: ohne FMA weichen EVs um bis zu 0,5 bb ab.
# GCC richtet den Stapel unter Windows nicht auf 32 Byte aus (GCC-Fehler 54412), AVX stürzt dort ab.
# Der Assembler-Schalter nimmt deshalb Befehle, die das nicht verlangen.
V3 = ["-march=x86-64-v3"]
V3_WIN_GCC = ["-Wa,-muse-unaligned-vector-move"]
SAFE = ["-std=c++17", "-O2", "-Wall", "-Wno-misleading-indentation"]
FAST = ["-std=c++17", "-O3", "-ffast-math", "-Wall", "-Wno-misleading-indentation"]
SOLVER = {"main": SAFE, "preflop": FAST, "postflop": FAST}
TESTS = {"tests": FAST, "postflop": FAST}


class EngineError(RuntimeError):
    pass


class EngineDied(EngineError):
    """Der Rechenkern ist weg: abgebrochen oder zu wenig Speicher."""


# ---------------------------------------------------------------- Bauen

def compiler() -> str:
    if own := os.environ.get("CXX"):
        if found := shutil.which(own):
            return found
        raise EngineError(f"Der Compiler aus der Variable CXX wurde nicht gefunden: {own}")
    for name in ("clang++", "g++") if MAC else ("g++", "clang++"):
        if found := shutil.which(name):
            return found
    if WIN:      # MSYS2 trägt sich nicht selbst in PATH ein
        for d in ("ucrt64", "mingw64", "clang64"):
            p = Path(os.environ.get("SystemDrive", "C:") + "/msys64", d, "bin", "g++.exe")
            if p.is_file():
                return str(p)
    raise EngineError("Kein C++-Compiler gefunden. Welcher nötig ist, steht in der README unter Bauen.")


def openmp(cxx: str) -> tuple[list[str], list[str]]:
    """Schalter für OpenMP beim Übersetzen und beim Binden. Apples Compiler bringt es nicht mit."""
    if not MAC or "clang" not in Path(cxx).name:
        return ["-fopenmp"], ["-fopenmp"]
    for d in (os.environ.get("LIBOMP"), "/opt/homebrew/opt/libomp", "/usr/local/opt/libomp"):
        if d and Path(d, "include", "omp.h").is_file():
            static = Path(d, "lib", "libomp.a")
            return ["-Xpreprocessor", "-fopenmp", f"-I{d}/include"], [str(static)] if static.is_file() else [f"-L{d}/lib", "-lomp"]
    raise EngineError("OpenMP fehlt. Im Terminal ausführen: brew install libomp")


def compile_(parts: dict[str, list[str]], out: Path, v3: bool = False) -> None:
    cxx = compiler()
    cpu = V3 + (V3_WIN_GCC if WIN and "clang" not in cxx.lower() else []) if v3 else []
    omp_c, omp_l = openmp(cxx)
    env = {**os.environ, "PATH": str(Path(cxx).parent) + os.pathsep + os.environ.get("PATH", "")}

    def run(*args: str) -> str:
        """Leer, wenn es geklappt hat, sonst die Meldung des Compilers."""
        try:
            r = subprocess.run([cxx, *args], cwd=ENGINE, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                               creationflags=subprocess.CREATE_NO_WINDOW if WIN else 0)
        except OSError as e:
            return str(e)
        return "" if r.returncode == 0 else r.stdout.strip() or f"Fehlercode {r.returncode}"

    try:
        # Erst im eigenen Ordner bauen, dann umbenennen: Ein Abbruch hinterlässt kein halbes Programm.
        with tempfile.TemporaryDirectory(prefix="bau-", dir=ENGINE) as t:
            tmp = Path(t).name
            for name, flags in parts.items():
                if err := run(*flags, *cpu, *omp_c, "-c", f"{name}.cpp", "-o", f"{tmp}/{name}.o"):
                    raise EngineError(f"Der Rechenkern ließ sich nicht bauen ({name}.cpp):\n{err[-1500:]}")
            objs = [f"{tmp}/{name}.o" for name in parts]
            stack = ["-Wl,--stack,16777216"] if WIN else []      # Windows gibt sonst nur 1 bis 2 MB
            # Statisch gebunden braucht das Programm keine Bibliotheken auf fremden Rechnern.
            # Wo die statischen fehlen (Fedora, Arch), reicht es für den eigenen.
            for static in ([] if MAC else [["-static"]]) + [[]]:
                if not (err := run(*objs, *static, *stack, *omp_l, "-o", f"{tmp}/fertig{EXE}")):
                    break
            else:
                if WIN and "libgomp" in err:      # MSYS2 liefert OpenMP seit GCC 16 als eigenes Paket
                    raise EngineError('OpenMP fehlt. Im Fenster "MSYS2 UCRT64" ausführen: pacman -S mingw-w64-ucrt-x86_64-libgomp')
                raise EngineError(f"Der Rechenkern ließ sich nicht binden:\n{err[-1500:]}")
            os.replace(Path(t, f"fertig{EXE}"), out)
    except OSError as e:
        raise EngineError(f"Der Rechenkern ließ sich nicht in {ENGINE} ablegen: {e}") from e


def build() -> None:
    """Baut den Rechenkern, falls er fehlt oder älter als sein Quellcode ist."""
    if PACKED:
        return
    newest = max(p.stat().st_mtime for p in ENGINE.iterdir() if p.suffix in (".cpp", ".h") and p.stem != "tests")

    def fresh(p: Path) -> bool:
        return p.is_file() and p.stat().st_mtime >= newest

    if not fresh(BIN):
        compile_(SOLVER, BIN)
    if X86 and not fresh(BIN_V3) and not fresh(NO_V3):
        try:
            compile_(SOLVER, BIN_V3, v3=True)
            NO_V3.unlink(missing_ok=True)
        except EngineError as e:      # dann rechnet die Basis, und der nächste Start versucht es nicht wieder
            log.warning("Fassung für AVX2 nicht gebaut: %s", e)
            BIN_V3.unlink(missing_ok=True)
            NO_V3.write_text(str(e), encoding="utf-8")


def runs_v3(exe: Path) -> bool:
    """Fragt ein Programm, ob der Prozessor AVX2 und FMA kann. Falsch auch, wenn es nicht startet."""
    try:
        r = subprocess.run([str(exe), "--v3"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=20, creationflags=subprocess.CREATE_NO_WINDOW if WIN else 0)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and r.stdout.strip() == b"1"


@functools.cache
def best() -> Path:
    """Das passende Programm für diesen Rechner. LEAKFINDER_KERN=basis erzwingt die Basis."""
    v3 = os.environ.get("LEAKFINDER_KERN") != "basis" and BIN_V3.is_file() and runs_v3(BIN) and runs_v3(BIN_V3)
    log.info("Rechenkern: %s", "AVX2 und FMA" if v3 else "Basis")
    return BIN_V3 if v3 else BIN


# ---------------------------------------------------------------- Rechnen

_gate = threading.Lock()                      # schützt die beiden nächsten Werte
_alive: set[subprocess.Popen] = set()
_stopped = False


def stop_all() -> None:
    """Beendet alle Rechenkerne. Danach startet keiner mehr."""
    global _stopped
    with _gate:
        _stopped = True
        ps = list(_alive)
        _alive.clear()
    for p in ps:
        p.kill()
    for p in ps:
        p.wait()


class Engine:
    def __init__(self, threads: int | None = None, nice: int = 0):
        self.lock = threading.RLock()
        self.threads = threads
        self.nice = nice
        self.p: subprocess.Popen | None = None
        self.real = None      # Prüfsumme der geladenen Realisierungstabelle

    def _start(self) -> None:
        env = dict(os.environ)
        if self.threads:
            env["OMP_NUM_THREADS"] = str(self.threads)
        env.setdefault("OMP_WAIT_POLICY", "passive")
        env.setdefault("OMP_STACKSIZE", "16M")      # der Baum wird rekursiv durchlaufen, der Standard ist je System anders
        cmd, flags = [str(best()), "."], 0
        if WIN:
            flags = subprocess.CREATE_NO_WINDOW | (subprocess.BELOW_NORMAL_PRIORITY_CLASS if self.nice else 0)
        elif self.nice:
            cmd = ["nice", "-n", str(self.nice)] + cmd
        with _gate:
            if _stopped:
                raise EngineDied("Das Programm wird beendet")
            for p in [p for p in _alive if p.poll() is not None]:
                _alive.discard(p)
            # Der Ordner der Tabellen kommt als cwd: C++ öffnet unter Windows keine Pfade mit beliebigen Zeichen.
            self.p = subprocess.Popen(cmd, cwd=TABLES, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      encoding="utf-8", env=env, bufsize=1, creationflags=flags)
            _alive.add(self.p)

    def call(self, cmd: str, on_progress=None, **kw) -> dict:
        with self.lock:
            try:
                if self.p is None or self.p.poll() is not None:
                    self._start()
                p = self.p
                p.stdin.write(json.dumps({"cmd": cmd, **kw}) + "\n")
                p.stdin.flush()
                while True:
                    line = p.stdout.readline()
                    if not line.endswith("\n"):      # leer oder mitten in der Antwort abgebrochen
                        self.p = None
                        raise EngineDied("Engine wurde beendet (zu wenig Speicher oder abgebrochen)")
                    r = json.loads(line)
                    if "progress" in r and "ok" not in r:
                        if on_progress:
                            on_progress(r)
                        continue
                    break
            except OSError as e:
                self.p = None
                raise EngineDied(f"Engine nicht erreichbar: {e}") from e
        if "error" in r:
            raise EngineError(r["error"])
        return r

    def kill(self) -> None:
        """Bricht eine laufende Rechnung ab, auch aus einem anderen Thread."""
        p = self.p
        if p and p.poll() is None:
            p.kill()

    def close(self) -> None:
        self.kill()
        p, self.p = self.p, None
        if p:
            p.wait()
            for f in (p.stdin, p.stdout):
                try:
                    f.close()
                except OSError:
                    pass


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(errors="replace")      # umgeleitet kennt Windows nicht jedes Zeichen im Pfad
    try:
        build()
        if sys.argv[1:] == ["test"]:
            exe = ENGINE / f"tests{EXE}"
            bad = 0
            for v3 in (False, True) if X86 and runs_v3(BIN) else (False,):
                print("Fassung für AVX2 und FMA:" if v3 else "Basis:", flush=True)
                compile_(TESTS, exe, v3)
                bad |= subprocess.run([str(exe)]).returncode
            sys.exit(bad)
        print(f"Rechenkern bereit: {best()}")
    except EngineError as e:
        sys.exit(str(e))
