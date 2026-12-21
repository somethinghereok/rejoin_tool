import glob
import json
import locale
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
HUB_CONFIG = os.path.join(HERE, "hub.json")
UI_PATH = os.path.join(HERE, "web_ui.html")
PHONE_CONFIG = "/data/data/com.termux/files/home/rejoin_tool/config.json"
PANEL_PORT = 8787
FORWARD_BASE = 9100
SCAN_EVERY = 20
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def load_hub_config():
    try:
        with open(HUB_CONFIG, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict):
            cfg = {}
    except (OSError, ValueError):
        cfg = {}
    changed = False
    if not str(cfg.get("token") or "").strip():
        cfg["token"] = secrets.token_urlsafe(9)
        changed = True
    if not isinstance(cfg.get("port"), int):
        cfg["port"] = 8800
        changed = True
    if not isinstance(cfg.get("devices"), list):
        cfg["devices"] = []
        changed = True
    if changed:
        with open(HUB_CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    return cfg


def run(args, timeout=15):
    try:
        p = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    enc = locale.getpreferredencoding(False) or "utf-8"
    return p.returncode, p.stdout.decode(enc, errors="replace")


def find_adb(cfg):
    given = str(cfg.get("adb") or os.environ.get("RJ_ADB") or "").strip()
    if given and os.path.isfile(given):
        return given
    if os.name == "nt":
        rc, out = run(["powershell", "-NoProfile", "-Command",
                       "(Get-Process dnplayer -ErrorAction SilentlyContinue | Select-Object -First 1).Path"], 20)
        path = out.strip()
        if path:
            cand = os.path.join(os.path.dirname(path), "adb.exe")
            if os.path.isfile(cand):
                return cand
        for pattern in (r"C:\LDPlayer\LDPlayer*\adb.exe", r"D:\LDPlayer\LDPlayer*\adb.exe",
                        r"E:\LDPlayer\LDPlayer*\adb.exe", r"C:\Program Files\LDPlayer*\adb.exe"):
            hits = sorted(glob.glob(pattern), reverse=True)
            if hits:
                return hits[0]
    return shutil.which("adb")


def ld_names(adb):
    console = os.path.join(os.path.dirname(adb), "ldconsole.exe")
    names = {}
    if not os.path.isfile(console):
        return names
    rc, out = run([console, "list2"], 10)
    for line in out.splitlines():
        parts = line.split(",")
        if len(parts) >= 2 and parts[0].strip().isdigit():
            names[int(parts[0])] = parts[1].strip()
    return names


def serial_index(serial):
    m = re.fullmatch(r"emulator-(\d+)", serial)
    if m:
        return (int(m.group(1)) - 5554) // 2
    m = re.fullmatch(r"(?:127\.0\.0\.1|localhost):(\d+)", serial)
    if m:
        return (int(m.group(1)) - 5555) // 2
    return None


class Hub:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.devices = {}
        self.adb = None
        self.tokens = {}

    def read_token(self, serial):
        for cmd in (f"cat {PHONE_CONFIG}", f"su -c 'cat {PHONE_CONFIG}'", f"su 0 cat {PHONE_CONFIG}"):
            rc, out = run([self.adb, "-s", serial, "shell", cmd], 10)
            start = out.find("{")
            if start < 0:
                continue
            try:
                data = json.loads(out[start:])
            except ValueError:
                continue
            tok = str(data.get("web_token") or "").strip()
            if tok:
                return tok
        return ""

    def scan(self):
        found = {}
        for i, d in enumerate(self.cfg.get("devices") or []):
            if isinstance(d, dict) and d.get("url"):
                found[f"m{i}"] = {"id": f"m{i}", "name": str(d.get("name") or d["url"]),
                                  "url": str(d["url"]).rstrip("/"), "token": str(d.get("token") or ""), "serial": None}
        if self.adb is None:
            self.adb = find_adb(self.cfg)
        if self.adb:
            run([self.adb, "start-server"], 20)
            rc, out = run([self.adb, "devices"], 15)
            serials = [l.split()[0] for l in out.splitlines()[1:] if l.strip().endswith("device")]
            names = ld_names(self.adb) if serials else {}
            used = set()
            for serial in serials:
                idx = serial_index(serial)
                port = FORWARD_BASE + idx if idx is not None and idx >= 0 else FORWARD_BASE + 50 + len(used)
                while port in used:
                    port += 1
                used.add(port)
                run([self.adb, "-s", serial, "forward", f"tcp:{port}", f"tcp:{PANEL_PORT}"], 10)
                if not self.tokens.get(serial):
                    self.tokens[serial] = self.read_token(serial)
                dev_id = f"ld{idx}" if idx is not None and idx >= 0 else re.sub(r"[^A-Za-z0-9]", "_", serial)
                name = names.get(idx) if idx is not None else None
                found[dev_id] = {"id": dev_id, "name": name or (f"LDPlayer {idx}" if idx is not None else serial),
                                 "url": f"http://127.0.0.1:{port}", "token": self.tokens[serial], "serial": serial}
        with self.lock:
            self.devices = found
        return found

    def loop(self):
        while True:
            try:
                self.scan()
            except Exception as exc:
                print(f"[hub] scan failed: {exc}", flush=True)
            time.sleep(SCAN_EVERY)

    def device(self, dev_id):
        with self.lock:
            return self.devices.get(dev_id)

    def call(self, dev, method, path, body=None, ctype=None, retry=True):
        req = urllib.request.Request(dev["url"] + path, data=body, method=method)
        if dev.get("token"):
            req.add_header("Authorization", "Bearer " + dev["token"])
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req, timeout=60 if "action" in path else 8) as r:
                return r.status, r.headers.get("Content-Type", "application/json"), r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401 and retry and dev.get("serial") and self.adb:
                tok = self.read_token(dev["serial"])
                if tok and tok != dev.get("token"):
                    self.tokens[dev["serial"]] = tok
                    dev["token"] = tok
                    return self.call(dev, method, path, body, ctype, retry=False)
            return e.code, e.headers.get("Content-Type", "application/json"), e.read()
        except Exception:
            return 502, "application/json", json.dumps({"ok": False, "error": "device_offline"}).encode()

    def summary(self, dev):
        row = {"id": dev["id"], "name": dev["name"], "online": False}
        code, _, raw = self.call(dev, "GET", "/api/status")
        if code != 200:
            row["error"] = "unauthorized" if code == 401 else "offline"
            return row
        try:
            d = json.loads(raw)
        except ValueError:
            row["error"] = "offline"
            return row
        insts = [i for i in d.get("instances") or [] if i.get("enabled") is not False]
        row.update({
            "online": True,
            "running": bool(d.get("daemon_alive")),
            "control": d.get("control") is not False,
            "clones": len(insts),
            "in_game": sum(1 for i in insts if i.get("status") == "RUNNING"),
            "queue": (d.get("counts") or {}).get("queue", 0),
            "label": (d.get("config_summary") or {}).get("device_name") or "",
        })
        return row


def lan_addresses():
    found = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in found:
                found.append(ip)
    except OSError:
        pass
    found.sort(key=lambda ip: 0 if ip.startswith("192.168.") else 1)
    return found


def make_handler(hub, token):
    pool = ThreadPoolExecutor(max_workers=16)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, ctype, body):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, code, obj):
            self.send(code, "application/json", json.dumps(obj).encode())

        def authorized(self):
            got = self.headers.get("Authorization", "")
            return secrets.compare_digest(got, "Bearer " + token)

        def handle_any(self, method):
            parsed = urlparse(self.path)
            path = parsed.path
            if method == "GET" and path == "/":
                with open(UI_PATH, "rb") as f:
                    html = f.read()
                self.send(200, "text/html; charset=utf-8", html.replace(b"<script>", b"<script>window.RJ_HUB=true;", 1))
                return
            if path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if path == "/api/ping":
                self.send_json(200, {"ok": True, "app": "rejoin_hub"})
                return
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "unauthorized"})
                return
            if method == "GET" and path == "/hub/devices":
                with hub.lock:
                    devs = sorted(hub.devices.values(), key=lambda d: d["id"])
                rows = list(pool.map(hub.summary, devs))
                self.send_json(200, {"ok": True, "hub": True, "devices": rows})
                return
            m = re.fullmatch(r"/d/([A-Za-z0-9_]+)(/.*)", path)
            if m:
                dev = hub.device(m.group(1))
                if not dev:
                    self.send_json(404, {"ok": False, "error": "device_not_found"})
                    return
                body = None
                if method == "POST":
                    n = int(self.headers.get("Content-Length") or 0)
                    body = self.rfile.read(n) if n else b""
                sub = m.group(2) + (("?" + parsed.query) if parsed.query else "")
                code, ctype, raw = hub.call(dev, method, sub, body, self.headers.get("Content-Type"))
                self.send(code, ctype, raw)
                return
            self.send_json(404, {"ok": False, "error": "not_found"})

        def do_GET(self):
            self.handle_any("GET")

        def do_POST(self):
            self.handle_any("POST")

    return Handler


def main():
    cfg = load_hub_config()
    hub = Hub(cfg)
    print("Looking for LDPlayer instances...", flush=True)
    devs = hub.scan()
    if hub.adb:
        print(f"adb: {hub.adb}", flush=True)
    else:
        print("adb not found. Set \"adb\" in hub.json to the full path of adb.exe.", flush=True)
    for d in sorted(devs.values(), key=lambda d: d["id"]):
        note = "" if d["token"] else "  (no password found: run web-setup in its Termux first)"
        print(f"  {d['name']}{note}", flush=True)
    threading.Thread(target=hub.loop, daemon=True).start()
    port = cfg["port"]
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(hub, cfg["token"]))
    except OSError as exc:
        print(f"Port {port} is busy ({exc}). Is the hub already running?", flush=True)
        return 1
    print("", flush=True)
    print("Hub ready. Open one of these:", flush=True)
    print(f"  On this PC:     http://127.0.0.1:{port}/?token={cfg['token']}", flush=True)
    for ip in lan_addresses():
        print(f"  Other devices:  http://{ip}:{port}/?token={cfg['token']}", flush=True)
    print("Keep this window open. Close it to stop the hub.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
