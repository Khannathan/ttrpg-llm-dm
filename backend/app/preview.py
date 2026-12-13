"""Local demo launcher. Open the browser once the listening socket is ready."""

import threading
import time
import webbrowser

import uvicorn


def main():
    server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=8014))

    def browse():
        while not server.started:
            time.sleep(0.1)
        webbrowser.open("http://127.0.0.1:8014/")

    threading.Thread(target=browse, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
