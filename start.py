"""Startet Leak Finder. Siehe README.md."""
import sys


def run():
    if sys.version_info < (3, 12):
        print("Leak Finder braucht Python 3.12 oder neuer. Installiert ist %d.%d." % sys.version_info[:2])
        return 1
    try:
        from app.launcher import main
    except ModuleNotFoundError as e:
        if (e.name or "").split(".")[0] != "app":
            raise
        print("Der Ordner app fehlt neben start.py. Die ZIP erst ganz entpacken (Rechtsklick, Alle extrahieren), dann start.py im neuen Ordner öffnen.")
        return 1
    return main()


if __name__ == "__main__":
    code = 1
    try:
        code = run()
    except Exception:
        import traceback
        traceback.print_exc()
    # Nach einem Doppelklick unter Windows verschwindet das Fenster sonst samt Meldung
    if code and sys.platform == "win32" and sys.stdin and sys.stdin.isatty():
        input("\nEnter drücken zum Schließen.")
    sys.exit(code)
