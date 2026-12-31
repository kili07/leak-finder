"""Wo das Programm seine eigenen Dateien findet und wo die des Nutzers liegen.

Ein gepacktes Programm (PyInstaller) entpackt sich in einen Ordner, der nach dem Ende
verschwindet. Deshalb liegen Programmdateien und Nutzerdaten nie am selben Ort, und
kein anderes Modul leitet einen Pfad aus __file__ ab.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

NAME = "LeakFinder"
PACKED = bool(getattr(sys, "frozen", False))
ROOT = Path(sys._MEIPASS) if PACKED else Path(__file__).resolve().parent.parent

STATIC = ROOT / "static"
TABLES = ROOT / "tables"      # Equity und Realisierung, für alle Nutzer gleich
ENGINE = ROOT / "engine"      # Ordner mit dem gebauten Rechenkern
PLAN = ROOT / "data" / "zielranges.json"      # eigene Ziel-Ranges, privat und freiwillig
OLD_DB = None if PACKED else ROOT / "data" / "solver.db"      # Ablage bis 2026-12-29


def data_dir() -> Path:
    """Ordner des Nutzers für Datenbank und Protokoll. LEAKFINDER_DATA_DIR verlegt ihn, etwa für Tests."""
    if p := os.environ.get("LEAKFINDER_DATA_DIR"):
        d = Path(p)
    elif sys.platform == "win32":
        d = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / NAME
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / NAME
    else:
        d = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / NAME
    d.mkdir(parents=True, exist_ok=True)
    return d
