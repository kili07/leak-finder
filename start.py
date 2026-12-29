"""Startet Leak Finder. Siehe README.md."""
import sys

if sys.version_info < (3, 12):
    sys.exit("Leak Finder braucht Python 3.12 oder neuer. Installiert ist %d.%d." % sys.version_info[:2])

from app.launcher import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
