"""Started by the desktop shell: python -m taarib <data folder>

Reads the access token from TAARIB_TOKEN, prints "READY <port>" once it accepts connections, and
exits when stdin closes, so it can never outlive the app, even after a crash.
"""

import os
import socket
import sys
import threading
from pathlib import Path

import uvicorn

from .api import create_app
from .live.windows import stay_fast, use_real_pixels
from .secrets_store import KeyringSecrets
from .store import Store
from .translator import refresh_labels


class Server(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started and sockets:
            print(f"READY {sockets[0].getsockname()[1]}", flush=True)


def main() -> None:
    use_real_pixels()
    stay_fast()
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    store = Store(folder / "taarib.db")
    refresh_labels(store)
    shell_pid = int(os.environ.pop("TAARIB_SHELL_PID", "0"))
    app = create_app(store, KeyringSecrets(), os.environ.pop("TAARIB_TOKEN"), shell_pid=shell_pid)

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    # The shell keeps one event stream open for as long as it runs, so do not wait for it to end.
    config = uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=1)
    server = Server(config)

    def stop_with_parent() -> None:
        sys.stdin.buffer.read()
        server.should_exit = True

    threading.Thread(target=stop_with_parent, daemon=True).start()
    server.run(sockets=[listener])
    store.close()


if __name__ == "__main__":
    main()
