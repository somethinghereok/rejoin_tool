import os
import secrets
import shlex
import subprocess
import sys
import time

from ipc import ipc_request
from lua_deploy import deploy_all_executors
from rjcore import (
    BASE,
    LOGDIR,
    PROFILES,
    Store,
    detect_packages,
    load_config,
    load_profile,
    save_config,
    su,
    sync_installed_instances,
)
from shared_hub import DEFAULT_HUB_DIR, ensure_hub_dirs, ingest_hot_cookies

TERMUX_PREFIX = "/data/data/com.termux/files/usr"
TERMUX_HOME = "/data/data/com.termux/files/home"
BOOT_SCRIPT = os.path.join(TERMUX_HOME, ".termux", "boot", "rejoin_boot.sh")
LAUNCHER = os.path.join(BASE, "rejoin")
PKILL_PATTERN = os.path.join(BASE, "[m]ain.py")
ROOT_ENV = (
    f"export PATH=\\$PATH:{TERMUX_PREFIX}/bin && export TERM=xterm-256color && "
    f"export TMPDIR={TERMUX_PREFIX}/tmp && export LD_LIBRARY_PATH={TERMUX_PREFIX}/lib"
)


def root_command(run_args=""):
    tail = f" {run_args}" if run_args else ""
    return f'su -c "{ROOT_ENV} && {LAUNCHER}{tail}"'


def build_boot_script(run_args="", command="run"):
    log_file = shlex.quote(os.path.join(BASE, "logs", "boot.log"))
    tail = f" {run_args}" if run_args else ""
    return (
        "#!/data/data/com.termux/files/usr/bin/bash\n"
        "command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock\n"
        "sleep 15\n"
        "if su -c id 2>/dev/null | grep -q 'uid=0'; then\n"
        f"    {root_command(command + tail)} >> {log_file} 2>&1\n"
        "else\n"
        f"    {shlex.quote(LAUNCHER)} {command}{tail} >> {log_file} 2>&1\n"
        "fi\n"
    )


def write_boot_script(run_args="", command="run"):
    os.makedirs(os.path.dirname(BOOT_SCRIPT), exist_ok=True)
    os.makedirs(LOGDIR, exist_ok=True)
    with open(BOOT_SCRIPT, "w") as f:
        f.write(build_boot_script(run_args, command=command))
    os.chmod(BOOT_SCRIPT, 0o700)
    _chown_like_base(os.path.dirname(BOOT_SCRIPT))
    _chown_like_base(BOOT_SCRIPT)
    return BOOT_SCRIPT


def remove_boot_script():
    if os.path.exists(BOOT_SCRIPT):
        os.remove(BOOT_SCRIPT)
        return True
    return False


def boot_mode():
    if not os.path.exists(BOOT_SCRIPT):
        return None
    try:
        with open(BOOT_SCRIPT) as f:
            body = f.read()
    except OSError:
        return "unknown"
    return "panel" if "rejoin panel" in body or "/rejoin panel" in body else "run"


def _chown_like_base(path):
    try:
        st = os.stat(BASE)
        if st.st_uid != 0 and os.geteuid() == 0:
            os.chown(path, st.st_uid, st.st_gid)
    except (OSError, AttributeError):
        pass


def monitor_running():
    res = ipc_request("ping", timeout=1.0)
    if res.get("ok"):
        return True, (res.get("result") or {}).get("pid")
    return False, None


def start_monitor(profile=None, target=None, rejoin_min=None, web=False, web_port=None, web_host=None, wait=3.0):
    alive, pid = monitor_running()
    if alive:
        return {"ok": True, "already_running": True, "pid": pid}
    cmd = [sys.executable, os.path.join(BASE, "main.py"), "run"]
    if profile:
        cmd += ["--profile", str(profile)]
    if target:
        cmd += ["--target", str(target)]
    if rejoin_min is not None:
        cmd += ["--rejoin-min", str(rejoin_min)]
    if web:
        cmd.append("--web")
        if web_port:
            cmd += ["--web-port", str(web_port)]
        if web_host:
            cmd += ["--web-host", str(web_host)]
    os.makedirs(LOGDIR, exist_ok=True)
    log_path = os.path.join(LOGDIR, "daemon.log")
    with open(log_path, "a") as lf:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=lf,
            stderr=lf,
            start_new_session=True,
            close_fds=True,
        )
    deadline = time.time() + max(0.0, wait)
    while time.time() < deadline:
        time.sleep(0.2)
        if monitor_running()[0]:
            return {"ok": True, "pid": proc.pid, "log": log_path}
        if proc.poll() is not None:
            return {"ok": False, "error": f"monitor exited with code {proc.returncode}, see {log_path}", "log": log_path}
    return {"ok": True, "pid": proc.pid, "pending": True, "log": log_path}


def stop_monitor(wait=8.0):
    res = ipc_request("stop", timeout=2.0)
    if res.get("ok"):
        deadline = time.time() + max(0.0, wait)
        while time.time() < deadline:
            if not monitor_running()[0]:
                return {"ok": True}
            time.sleep(0.3)
        return {"ok": True, "pending": True}
    return {"ok": True, "not_running": True}


def quick_setup_core(profile_name=None, target=None):
    cfg = load_config()
    store = Store()
    sync_installed_instances(cfg, store, auto_add=True, prune_uninstalled=True, persist=False)
    pkgs = detect_packages(prefix=cfg.get("package_prefix", ""))
    if not pkgs:
        save_config(cfg)
        return {"ok": False, "error": "no_roblox_packages", "packages": []}
    prof_name = profile_name or "default"
    try:
        prof = load_profile(prof_name)
    except FileNotFoundError:
        return {"ok": False, "error": f"profile_not_found:{prof_name}", "packages": pkgs}

    target = (target or "").strip()
    by_pkg = {i["package"]: i for i in cfg["instances"] if i.get("package")}
    for p in pkgs:
        if p in by_pkg:
            by_pkg[p]["profile"] = prof_name
            if target:
                by_pkg[p]["target"] = target
            by_pkg[p]["enabled"] = True
    save_config(cfg)
    ipc_request("reload_config", timeout=1.5)

    hub_dir = cfg.get("download_hub_dir") or DEFAULT_HUB_DIR
    ensure_hub_dirs(hub_dir)
    store.ensure_files()
    hot_added = ingest_hot_cookies(store, hub_dir=hub_dir)

    extra_lua = None
    if prof.get("lua"):
        extra_lua = prof["lua"] if os.path.isabs(prof["lua"]) else os.path.join(PROFILES, "lua", prof["lua"])
    deployed = deploy_all_executors(
        extra_lua_path=extra_lua,
        packages=pkgs,
        sync_shared=bool(cfg.get("sync_shared_scripts", True)),
    )
    return {
        "ok": True,
        "packages": pkgs,
        "profile": prof_name,
        "deployed": len(deployed),
        "cookies_added": hot_added,
    }


def ensure_web_token(cfg):
    tok = str(cfg.get("web_token") or "").strip()
    if not tok:
        tok = secrets.token_urlsafe(9)
        cfg["web_token"] = tok
    return tok


def lan_ips():
    rc, out, _ = su("ip -4 -o addr show scope global", 5)
    found = []
    if rc == 0:
        for line in out.splitlines():
            parts = line.split()
            if "inet" in parts:
                addr = parts[parts.index("inet") + 1].split("/")[0]
                if not addr.startswith("127.") and addr not in found:
                    found.append(addr)

    def rank(addr):
        if addr.startswith("192.168."):
            return 0
        if addr.startswith("10."):
            return 1
        return 2

    return sorted(found, key=rank)


def lan_ip():
    ips = lan_ips()
    return ips[0] if ips else None

