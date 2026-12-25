import socket
import threading
import time
import urllib.request
import webview

from app import app, create_database


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def _run_server(port):
    create_database()
    app.run(host='127.0.0.1', port=port, debug=False, use_reloader=False)


if __name__ == '__main__':
    port = _free_port()
    url = f'http://127.0.0.1:{port}'
    t = threading.Thread(target=_run_server, args=(port,), daemon=True)
    t.start()

    for _ in range(40):
        try:
            urllib.request.urlopen(url, timeout=1)
            break
        except Exception:
            time.sleep(0.15)

    webview.create_window(
        'School Asset App — Government School Asset System',
        url,
        width=1280,
        height=820,
        min_size=(900, 620),
    )
    webview.start()
