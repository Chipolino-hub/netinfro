"""Entry point for Python and the standalone Windows build."""
import os
from pathlib import Path
import sys


def main():
    if getattr(sys,"frozen",False) and not os.getenv("NETINFRA_ENV_FILE"):
        folder = Path(sys.executable).resolve().parent
        candidates = (folder / ".env", folder.parent.parent / ".env")
        os.environ["NETINFRA_ENV_FILE"] = str(next((p for p in candidates if p.is_file()),candidates[0]))
    from desktop.window import MainWindow, make_application

    app = make_application()
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
