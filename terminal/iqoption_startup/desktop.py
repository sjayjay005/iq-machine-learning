"""
Native desktop window for IQ Terminal.

    python -m iqoption_startup.desktop

Runs the existing FastAPI app on a loopback port in a background thread and
hosts it in a native WebKit window -- a real application window with a dock
icon, no browser chrome, no address bar. The UI is the same one the web
server serves, so there is exactly one frontend to maintain.

Falls back to the default browser if pywebview is unavailable, rather than
failing to start at all.
"""
import logging
import socket
import threading
import time
import urllib.request

logger = logging.getLogger(__name__)

TITLE = "IQ Terminal"
HOST = "127.0.0.1"


def _free_port():
    """Ask the OS for an unused port, so two copies can run side by side."""
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def _serve(port):
    import uvicorn
    from .presentation.web.server import app
    uvicorn.run(app, host=HOST, port=port, log_level="warning")


def _wait_until_up(url, timeout=20.0):
    """Block until the server answers, so the window never opens on a
    connection error."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1):
                return True
        except Exception:
            time.sleep(0.15)
    return False


def main():
    logging.basicConfig(level=logging.WARNING)
    port = _free_port()
    url = f"http://{HOST}:{port}"

    threading.Thread(target=_serve, args=(port,), daemon=True).start()
    if not _wait_until_up(url):
        print(f"Server did not start on {url}")
        return 1

    try:
        import webview
    except ImportError:
        print("pywebview is not installed; opening in your browser instead.")
        print("  pip install pywebview")
        import webbrowser
        webbrowser.open(url)
        try:
            # The server thread is a daemon, so hold the process open while
            # the browser tab is in use.
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return 0

    webview.create_window(
        TITLE,
        url,
        width=1440,
        height=900,
        min_size=(1024, 680),
        background_color="#0b1017",   # matches --bg: no white flash on open
    )
    webview.start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
