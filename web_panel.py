import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
from urllib.parse import parse_qs, urlparse

from ipc import DEFAULT_IPC_SOCK, ipc_request
from rjcore import (
    CHANGE_CONFIG,
    LOGDIR,
    PROFILES,
    TMP,
    Store,
    list_profiles,
    load_change_config,
    load_config,
    load_json,
    mask,
    save_change_config,
    save_config,
    save_json,
    short,
    su,
)
from shared_hub import mirror_outputs_to_download
from sysutils import (
    capture_screenshot,
    get_system_stats,
    optimize_cloud_device,
    send_discord_embed,
    sort_roblox_tabs,
)

CONFIG_FIELDS = {
    "device_name": "str",
    "webhook": "str",
    "webhook_change_url": "str",
    "webhook_alert_url": "str",
    "webhook_ping": "str",
    "webhook_interval_minutes": "num",
    "webhook_screenshot": "bool",
    "auto_clean_ram_minutes": "num",
    "stagger_launch_seconds": "num",
    "auto_dismiss_anr": "bool",
    "server_hop_on_disconnect": "bool",
    "error_264_action": ("cooldown", "rotate"),
    "change_acc_cus": "bool",
    "change_acc_bf": "bool",
    "kill_all_on_crash": "bool",
    "auto_block_accounts": "bool",
    "download_hub_sync": "bool",
    "stay_awake": "bool",
}

PROFILE_FIELDS = {
    "rejoin_after_minutes": "num",
    "rotate_after_minutes": "num",
    "heartbeat_timeout": "num",
    "launch_grace": "num",
    "max_rejoins_before_rotate": "num",
    "check_method": ("hybrid", "executor", "online"),
    "when_no_cookies": ("wait", "stop"),
    "clear_cache_on_rejoin": "bool",
    "server_hop": "bool",
    "fps_cap": "num",
    "max_ram_mb": "num",
    "window_mode": ("freeform", "fullscreen"),
}


def _coerce(kind, value, current=None):
    if isinstance(kind, tuple):
        v = str(value)
        if v not in kind:
            raise ValueError(f"must be one of {', '.join(kind)}")
        return v
    if kind == "bool":
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if kind == "num":
        f = float(value)
        if f < 0:
            raise ValueError("must be 0 or more")
        return int(f) if f.is_integer() else f
    return str(value or "").strip()


def _tail_file(path, max_lines=200, max_bytes=65536):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read().decode("utf-8", errors="ignore")
    except OSError:
        return []
    lines = [l for l in data.splitlines() if l.strip()]
    return [mask(l) for l in lines[-max_lines:]]


WEB_UI_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_ui.html")


def _load_ui():
    with open(WEB_UI_PATH, "rb") as f:
        return f.read()


def _sanitize_instances(instances):
    safe = []
    for row in instances or []:
        d = dict(row)
        if "cookie" in d:
            d["cookie"] = short(d["cookie"])
        safe.append(d)
    return safe


class WebPanelServer:

    def __init__(
        self,
        host="127.0.0.1",
        port=8787,
        token="",
        manager=None,
        store=None,
        change_config_path=None,
        ipc_sock_path=DEFAULT_IPC_SOCK,
        standalone_control=False,
    ):
        self.host = host or "127.0.0.1"
        self.port = int(port)
        self.token = str(token or "")
        self.manager = manager
        self.store = store or (manager.store if manager else Store())
        self.change_config_path = change_config_path or (manager.change_config_path if manager else CHANGE_CONFIG)
        self.ipc_sock_path = ipc_sock_path
        self.standalone_control = bool(standalone_control) and manager is None
        self._httpd = None
        self._thread = None
        self._busy = threading.Lock()

    @property
    def url(self):
        if self._httpd:
            h, p = self._httpd.server_address[:2]
            disp_host = "127.0.0.1" if h == "0.0.0.0" else h
            return f"http://{disp_host}:{p}"
        return f"http://{self.host}:{self.port}"

    def _is_authorized(self, handler):
        if not self.token:
            return True
        auth = handler.headers.get("Authorization", "")
        candidate = ""
        if auth.lower().startswith("bearer "):
            candidate = auth[7:].strip()
        if not candidate:
            candidate = handler.headers.get("X-API-Token", "").strip()
        if not candidate:
            qs = parse_qs(urlparse(handler.path).query)
            candidate = (qs.get("token") or [""])[0].strip()
        return bool(candidate) and hmac.compare_digest(candidate, self.token)

    def _reload_monitor(self):
        if self.manager:
            self.manager.reload_config()
        else:
            ipc_request("reload_config", sock_path=self.ipc_sock_path, timeout=1.5)

    def _config_summary(self, cfg):
        return {
            "device_name": cfg.get("device_name", ""),
            "download_hub_sync": bool(cfg.get("download_hub_sync", True)),
            "server_hop_on_disconnect": bool(cfg.get("server_hop_on_disconnect", False)),
            "error_264_action": cfg.get("error_264_action", "cooldown"),
            "sort_tabs": bool(cfg.get("sort_tabs", True)),
            "sort_tabs_mode": str(cfg.get("sort_tabs_mode") or "left_to_right"),
            "tiny_sort_tabs": bool(cfg.get("tiny_sort_tabs", False)),
            "sort_tabs_interval_seconds": int(cfg.get("sort_tabs_interval_seconds") or 15),
        }

    def _merge_config_instances(self, rows, cfg):
        by_name = {i.get("name"): i for i in cfg.get("instances") or [] if i.get("name")}
        seen = set()
        out = []
        for r in rows:
            c = by_name.get(r.get("name")) or {}
            r["enabled"] = bool(c.get("enabled", True))
            r["target"] = c.get("target", "")
            seen.add(r.get("name"))
            out.append(r)
        assigned = self.store.all_assigned()
        for name, c in by_name.items():
            if name in seen:
                continue
            a = assigned.get(name) or {}
            out.append({
                "name": name,
                "package": c.get("package", ""),
                "profile_name": c.get("profile", "default"),
                "username": a.get("username", "-"),
                "status": "IDLE" if c.get("enabled", True) else "STOPPED",
                "enabled": bool(c.get("enabled", True)),
                "target": c.get("target", ""),
                "check_method": "-",
                "hb_age": None,
                "ram_mb": None,
                "rejoin_count": 0,
                "rotate_count": 0,
                "last_event": "",
                "last_error_code": None,
            })
        return out

    def _collect_status(self):
        cfg = self.manager.config if self.manager else load_config()
        base = {
            "ok": True,
            "control": self.standalone_control,
            "monitor_keep_running": bool(cfg.get("monitor_keep_running", False)),
            "change_config": load_change_config(self.change_config_path),
            "config_summary": self._config_summary(cfg),
        }
        if self.manager:
            return {
                **base,
                "daemon_alive": True,
                "instances": self._merge_config_instances(_sanitize_instances(self.manager.snapshot()), cfg),
                "counts": self.store.counts(),
                "switched": self.store.switched_counts(),
                "system": get_system_stats(),
                "logs": [mask(l) for l in self.manager._recent_logs(40)],
            }

        res = ipc_request("status", sock_path=self.ipc_sock_path, timeout=1.5)
        if res.get("ok"):
            r = res["result"]
            return {
                **base,
                "daemon_alive": True,
                "instances": self._merge_config_instances(_sanitize_instances(r.get("instances") or []), cfg),
                "counts": r.get("counts") or self.store.counts(),
                "switched": r.get("switched") or self.store.switched_counts(),
                "system": r.get("system") or get_system_stats(),
                "logs": [mask(l) for l in (r.get("logs") or [])],
            }

        return {
            **base,
            "daemon_alive": False,
            "instances": self._merge_config_instances([], cfg),
            "counts": self.store.counts(),
            "switched": self.store.switched_counts(),
            "system": get_system_stats(),
            "logs": [],
        }

    def _settings(self):
        from control import boot_mode

        cfg = load_config()
        profiles = list_profiles()
        prof_vals = {}
        from rjcore import load_profile

        for name in profiles:
            try:
                p = load_profile(name)
            except Exception:
                continue
            prof_vals[name] = {k: p.get(k) for k in PROFILE_FIELDS}
        return {
            "ok": True,
            "config": {k: cfg.get(k) for k in CONFIG_FIELDS},
            "config_fields": {k: (list(v) if isinstance(v, tuple) else v) for k, v in CONFIG_FIELDS.items()},
            "profile_fields": {k: (list(v) if isinstance(v, tuple) else v) for k, v in PROFILE_FIELDS.items()},
            "profiles": profiles,
            "profile_values": prof_vals,
            "instances": [
                {"name": i.get("name"), "package": i.get("package"), "profile": i.get("profile", "default"),
                 "target": i.get("target", ""), "enabled": bool(i.get("enabled", True))}
                for i in cfg.get("instances") or []
            ],
            "boot_mode": boot_mode(),
            "monitor_keep_running": bool(cfg.get("monitor_keep_running", False)),
            "control": self.standalone_control,
        }

    def _save_settings(self, body):
        updates = body.get("config") or {}
        if not isinstance(updates, dict):
            return {"ok": False, "error": "bad_request"}
        cfg = load_config()
        for k, v in updates.items():
            kind = CONFIG_FIELDS.get(k)
            if kind is None:
                continue
            try:
                cfg[k] = _coerce(kind, v)
            except (TypeError, ValueError) as e:
                return {"ok": False, "error": f"{k}: {e}"}
        save_config(cfg)
        self._reload_monitor()
        return {"ok": True}

    def _save_profile(self, body):
        name = str(body.get("name") or "")
        if name not in list_profiles():
            return {"ok": False, "error": "profile_not_found"}
        fields = body.get("fields") or {}
        path = os.path.join(PROFILES, f"{name}.json")
        data = load_json(path, {}) or {}
        for k, v in fields.items():
            kind = PROFILE_FIELDS.get(k)
            if kind is None:
                continue
            try:
                data[k] = _coerce(kind, v)
            except (TypeError, ValueError) as e:
                return {"ok": False, "error": f"{k}: {e}"}
        save_json(path, data)
        self._reload_monitor()
        return {"ok": True}

    def _update_instance(self, body):
        name = str(body.get("name") or "")
        cfg = load_config()
        row = next((i for i in cfg.get("instances") or [] if i.get("name") == name), None)
        if row is None:
            return {"ok": False, "error": "instance_not_found"}
        if "enabled" in body:
            row["enabled"] = bool(body["enabled"])
        if "profile" in body:
            if body["profile"] not in list_profiles():
                return {"ok": False, "error": "profile_not_found"}
            row["profile"] = body["profile"]
        if "target" in body:
            row["target"] = str(body["target"] or "").strip()
        save_config(cfg)
        self._reload_monitor()
        if body.get("enabled") is False and row.get("package"):
            from rjcore import force_stop
            force_stop(row["package"])
        return {"ok": True}

    def _set_keep_running(self, value):
        cfg = load_config()
        cfg["monitor_keep_running"] = bool(value)
        save_config(cfg)

    def _control_action(self, action, body):
        import control

        if not self.standalone_control:
            return {"ok": False, "error": "use_rejoin_panel_for_this"}
        if not self._busy.acquire(blocking=False):
            return {"ok": False, "error": "busy"}
        try:
            if action == "monitor_start":
                self._set_keep_running(True)
                res = control.start_monitor(wait=6.0)
                return {**res, "message": "Auto-rejoin started" if res.get("ok") else None}
            if action == "monitor_stop":
                self._set_keep_running(False)
                res = control.stop_monitor()
                return {**res, "message": "Auto-rejoin stopped"}
            if action == "monitor_restart":
                self._set_keep_running(True)
                control.stop_monitor()
                res = control.start_monitor(wait=6.0)
                return {**res, "message": "Auto-rejoin restarted" if res.get("ok") else None}
            if action == "detect_clones":
                res = control.quick_setup_core(body.get("profile") or None, body.get("target") or None)
                if res.get("ok"):
                    res["message"] = f"Found {len(res['packages'])} clone(s)"
                return res
            if action == "boot_enable":
                control.write_boot_script(command="panel")
                return {"ok": True, "message": "Start on boot is on"}
            if action == "boot_disable":
                control.remove_boot_script()
                return {"ok": True, "message": "Start on boot is off"}
        finally:
            self._busy.release()
        return {"ok": False, "error": f"unknown_action:{action}"}

    def _handle_action(self, body):
        action = str(body.get("action") or "").strip()
        inst = str(body.get("instance") or "").strip()
        cfg = self.manager.config if self.manager else load_config()
        pkgs = [i.get("package") for i in cfg.get("instances") or [] if i.get("package")]

        if action in ("monitor_start", "monitor_stop", "monitor_restart", "detect_clones", "boot_enable", "boot_disable"):
            return self._control_action(action, body)

        if action == "validate_cookies":
            summary = self.store.prune_invalid_cookies()
            summary.pop("details", None)
            return {"ok": True, "result": summary, "message": "Check finished"}

        if action == "rejoin_instance":
            if self.manager:
                ok = self.manager.force_rejoin(inst or "all", reason="web_rejoin")
                return {"ok": ok, "action": action, "instance": inst}
            return ipc_request("rejoin", {"instance": inst or "all", "reason": "web_rejoin"}, sock_path=self.ipc_sock_path)

        if action == "rotate_instance":
            if self.manager:
                ok = self.manager.force_rotate(inst, reason="web_rotate")
                return {"ok": ok, "action": action, "instance": inst}
            return ipc_request("rotate", {"instance": inst, "reason": "web_rotate"}, sock_path=self.ipc_sock_path)

        if action == "stop_instance":
            target_pkg = next((i.get("package") for i in cfg.get("instances", []) if i.get("name") == inst), None)
            if not target_pkg:
                return {"ok": False, "error": "instance_not_found"}
            from rjcore import force_stop
            force_stop(target_pkg)
            return {"ok": True, "stopped": target_pkg}

        if action in ("sort_tabs", "tiny_tabs"):
            req_mode = str(body.get("mode") or ("tiny" if action == "tiny_tabs" else cfg.get("sort_tabs_mode") or "left_to_right"))
            tiny = action == "tiny_tabs" or req_mode == "tiny"
            if self.manager:
                resized = sort_roblox_tabs([w.state.package for w in self.manager.workers.values()], tiny=tiny, mode=req_mode)
                return {"ok": True, "resized": resized, "mode": req_mode}
            res = ipc_request("sort_tabs", {"tiny": tiny, "mode": req_mode}, sock_path=self.ipc_sock_path)
            if res.get("ok"):
                return {**res, "mode": req_mode}
            return {"ok": True, "resized": sort_roblox_tabs(pkgs, tiny=tiny, mode=req_mode), "mode": req_mode}

        if action == "set_tab_layout":
            valid_modes = {"left_to_right", "horizontal_strip", "grid", "tiny"}
            req_mode = str(body.get("mode") or cfg.get("sort_tabs_mode") or "left_to_right")
            if req_mode not in valid_modes:
                req_mode = "left_to_right"
            sort_on = bool(body.get("sort_tabs", True))
            cur_cfg = load_config()
            cur_cfg["sort_tabs"] = sort_on
            cur_cfg["sort_tabs_mode"] = req_mode
            cur_cfg["tiny_sort_tabs"] = (req_mode == "tiny")
            save_config(cur_cfg)
            self._reload_monitor()
            resized = 0
            if sort_on:
                target_pkgs = [w.state.package for w in self.manager.workers.values()] if self.manager else pkgs
                resized = sort_roblox_tabs(target_pkgs, tiny=(req_mode == "tiny"), mode=req_mode)
            return {"ok": True, "sort_tabs": sort_on, "mode": req_mode, "resized": resized}

        if action == "clean_ram":
            rc, _, _ = su("am kill-all", 15)
            return {"ok": rc == 0}

        if action == "optimize_cloud":
            return {"ok": True, "result": optimize_cloud_device(pkgs)}

        if action == "reload_config":
            if self.manager:
                return {"ok": True, "result": self.manager.reload_config()}
            return ipc_request("reload_config", sock_path=self.ipc_sock_path)

        if action == "sync_download":
            hub_dir = cfg.get("download_hub_dir") or "/storage/emulated/0/Download/RejoinTool"
            n = mirror_outputs_to_download(self.store, self.change_config_path, hub_dir=hub_dir)
            return {"ok": True, "mirrored": n}

        if action == "webhook_test":
            wh = (cfg.get("webhook") or "").strip()
            if not wh:
                return {"ok": False, "error": "webhook_not_configured"}
            ok = send_discord_embed(wh, "Web Panel Webhook Test", "Triggered from the Rejoin Tool web panel.", color=0x57F287)
            return {"ok": ok}

        return {"ok": False, "error": f"unknown_action:{action}"}

    def start(self):
        panel = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt, *_args):
                return

            def _send_json(self, code, obj):
                data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def _read_json(self):
                try:
                    length = min(262144, max(0, int(self.headers.get("Content-Length") or 0)))
                    raw = self.rfile.read(length) if length else b"{}"
                    obj = json.loads(raw.decode("utf-8"))
                    return obj if isinstance(obj, dict) else {}
                except Exception:
                    return {}

            def do_GET(self):
                parsed = urlparse(self.path)
                path = parsed.path
                if path == "/":
                    body = _load_ui()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if path == "/favicon.ico":
                    self.send_response(204)
                    self.end_headers()
                    return

                if path == "/api/ping":
                    self._send_json(200, {"ok": True, "app": "rejoin_tool"})
                    return

                if not panel._is_authorized(self):
                    self._send_json(401, {"ok": False, "error": "unauthorized"})
                    return

                if path == "/api/status":
                    self._send_json(200, panel._collect_status())
                    return

                if path == "/api/settings":
                    self._send_json(200, panel._settings())
                    return

                if path == "/api/logs":
                    lines = _tail_file(os.path.join(LOGDIR, "rejoin.log"))
                    self._send_json(200, {"ok": True, "lines": lines})
                    return

                if path == "/api/switched":
                    sw_data = {}
                    if os.path.isdir(panel.store.switched_dir):
                        for fname in sorted(os.listdir(panel.store.switched_dir)):
                            if fname.endswith(".txt"):
                                p = os.path.join(panel.store.switched_dir, fname)
                                with open(p, encoding="utf-8", errors="ignore") as f:
                                    rows = [mask(l.strip()) for l in f if l.strip()]
                                sw_data[fname[:-4]] = rows[-50:]
                    self._send_json(200, {"ok": True, "counts": panel.store.switched_counts(), "items": sw_data})
                    return

                if path == "/api/screenshot.png":
                    cand = os.path.join(TMP, f"web_screen_{threading.get_ident()}.png")
                    try:
                        if not capture_screenshot(cand):
                            self._send_json(503, {"ok": False, "error": "screenshot_unavailable"})
                            return
                        with open(cand, "rb") as f:
                            img = f.read()
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(img)))
                        self.end_headers()
                        self.wfile.write(img)
                    finally:
                        if os.path.exists(cand):
                            try:
                                os.remove(cand)
                            except OSError:
                                pass
                    return

                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_POST(self):
                parsed = urlparse(self.path)
                path = parsed.path
                if not panel._is_authorized(self):
                    self._send_json(401, {"ok": False, "error": "unauthorized"})
                    return
                body = self._read_json()

                if path == "/api/action":
                    res = panel._handle_action(body)
                    self._send_json(200 if res.get("ok") else 400, res)
                    return

                if path == "/api/settings":
                    res = panel._save_settings(body)
                    self._send_json(200 if res.get("ok") else 400, res)
                    return

                if path == "/api/profile":
                    res = panel._save_profile(body)
                    self._send_json(200 if res.get("ok") else 400, res)
                    return

                if path == "/api/instances":
                    res = panel._update_instance(body)
                    self._send_json(200 if res.get("ok") else 400, res)
                    return

                if path == "/api/cookies":
                    text = str(body.get("text") or "")
                    added = panel.store.add_cookies(text)
                    pruned = None
                    if body.get("prune"):
                        pruned = panel.store.prune_invalid_cookies()
                    self._send_json(200, {"ok": True, "added": added, "pruned": pruned, "counts": panel.store.counts()})
                    return

                if path == "/api/links":
                    inst = str(body.get("instance") or "all").strip()
                    target = str(body.get("target") or "").strip()
                    cfg = load_config()
                    updated = 0
                    for row in cfg.get("instances") or []:
                        if inst == "all" or row.get("name") == inst or row.get("package") == inst:
                            row["target"] = target
                            updated += 1
                    save_config(cfg)
                    panel._reload_monitor()
                    self._send_json(200, {"ok": True, "updated": updated})
                    return

                if path == "/api/change-config":
                    cur = load_change_config(panel.change_config_path)
                    cur.update(body)
                    saved = save_change_config(cur, path=panel.change_config_path)
                    panel._reload_monitor()
                    self._send_json(200, {"ok": True, "change_config": saved})
                    return

                self._send_json(404, {"ok": False, "error": "not_found"})

        ThreadingHTTPServer.allow_reuse_address = True
        ThreadingHTTPServer.daemon_threads = True
        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True, name="rejoin-web")
        self._thread.start()
        return self.url

    def stop(self):
        if self._httpd:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
            self._thread = None
