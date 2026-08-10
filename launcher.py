import socket
import threading
import webbrowser
import time

from app import app


def run_server():
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False,
        use_reloader=False
    )


def get_lan_ip():
    """Best-effort local network IP so we can print a shareable URL."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


threading.Thread(target=run_server, daemon=True).start()

time.sleep(2)

lan_ip = get_lan_ip()
print("=" * 60)
print("Disposition Dashboard is running.")
print("On this PC:      http://127.0.0.1:5000")
print(f"For others on the same network/VPN: http://{lan_ip}:5000")
print("Share the second link with your team - they do NOT need")
print("to run this program themselves, just open that link in a browser.")
print("Keep this window/program open - closing it stops the dashboard.")
print("=" * 60)

webbrowser.open("http://127.0.0.1:5000")

while True:
    time.sleep(1)