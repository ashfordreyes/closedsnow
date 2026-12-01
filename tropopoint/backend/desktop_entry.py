"""Entry point for the desktop app's backend sidecar (frozen with PyInstaller).

The Tauri shell picks a free loopback port, passes it in TROPOPOINT_PORT, and waits for
`/healthz` before it opens the window. Run by hand for development:

    TROPOPOINT_PORT=8000 python desktop_entry.py
"""
import multiprocessing
import os
import sys
import threading

import uvicorn


def exit_when_parent_closes_stdin() -> None:
    """Shut down when the desktop shell goes away, however it went.

    A frozen one-file build runs as a bootloader plus a child, so killing the process the
    shell spawned can leave the server running. The shell keeps this process's stdin open
    for as long as it lives; the pipe closing means it has exited or crashed.
    """
    def watch() -> None:
        try:
            sys.stdin.buffer.read()
        finally:
            os._exit(0)

    threading.Thread(target=watch, daemon=True).start()


def main() -> None:
    from app.main import app

    # Opt-in: run by hand under nohup or /dev/null, stdin is already closed.
    if os.environ.get("TROPOPOINT_EXIT_ON_STDIN_CLOSE") == "1":
        exit_when_parent_closes_stdin()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("TROPOPOINT_PORT", "8000")), log_level="warning")


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
