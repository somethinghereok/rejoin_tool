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


WEB_UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0b0f17">
<title>Rejoin Tool</title>
<style>
:root{
  --bg:#0b0f17;--card:#131a26;--card2:#182131;--line:#243045;--text:#e6ebf3;--muted:#8a97ab;
  --acc:#4f8cff;--ok:#2fbf71;--warn:#f0a531;--err:#ef5350;--r:12px;
  font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-size:15px;line-height:1.4;padding-bottom:76px}
header{position:sticky;top:0;z-index:5;background:rgba(11,15,23,.92);backdrop-filter:blur(8px);border-bottom:1px solid var(--line);padding:12px 16px;display:flex;align-items:center;gap:10px}
header h1{font-size:17px;margin:0;font-weight:650;flex:1}
.dot{width:10px;height:10px;border-radius:50%;background:var(--muted);display:inline-block}
.dot.on{background:var(--ok);box-shadow:0 0 0 4px rgba(47,191,113,.18)}
main{max-width:980px;margin:0 auto;padding:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:14px;margin-bottom:12px}
.card h2{font-size:15px;margin:0 0 10px;font-weight:650}
.hint{color:var(--muted);font-size:13px;margin:4px 0 10px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.row>*{flex:1 1 auto}
.grow{flex:1 1 220px}
button{font:inherit;border:1px solid var(--line);background:var(--card2);color:var(--text);border-radius:10px;padding:10px 14px;cursor:pointer;min-height:42px;font-weight:550}
button:active{transform:translateY(1px)}
button.pri{background:var(--acc);border-color:var(--acc);color:#fff}
button.ok{background:var(--ok);border-color:var(--ok);color:#06150d}
button.err{background:transparent;border-color:var(--err);color:var(--err)}
button.big{font-size:17px;padding:14px 18px;min-height:54px;width:100%}
button:disabled{opacity:.5;cursor:default}
input,select,textarea{font:inherit;width:100%;background:#0e141f;color:var(--text);border:1px solid var(--line);border-radius:10px;padding:10px 12px;min-height:42px}
textarea{min-height:110px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13px}
label.f{display:block;font-size:13px;color:var(--muted);margin:10px 0 4px}
.sw{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 0;border-top:1px solid var(--line)}
.sw:first-of-type{border-top:0}
.sw span{flex:1}
.sw small{display:block;color:var(--muted);font-size:12px}
.sw input{width:auto;min-height:0;transform:scale(1.35)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-bottom:12px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:12px}
.kpi b{display:block;font-size:22px;font-weight:650}
.kpi span{color:var(--muted);font-size:12.5px}
.status-big{display:flex;align-items:center;gap:12px;margin-bottom:12px}
.status-big .t{font-size:20px;font-weight:650}
.clone{border:1px solid var(--line);border-radius:10px;padding:12px;margin-top:10px;background:var(--card2)}
.clone .top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.clone .nm{font-weight:650;flex:1}
.clone .meta{color:var(--muted);font-size:12.5px;margin:6px 0 10px;word-break:break-all}
.badge{font-size:12px;padding:3px 9px;border-radius:999px;border:1px solid var(--line);color:var(--muted);white-space:nowrap}
.badge.RUNNING{color:var(--ok);border-color:rgba(47,191,113,.5)}
.badge.LAUNCHING,.badge.REJOINING,.badge.ROTATING{color:var(--acc);border-color:rgba(79,140,255,.5)}
.badge.WAITING_COOKIE,.badge.PAUSED_CHALLENGE{color:var(--warn);border-color:rgba(240,165,49,.5)}
.badge.ERROR{color:var(--err);border-color:rgba(239,83,80,.5)}
.clone .acts{display:flex;gap:8px;flex-wrap:wrap}
.clone .acts button{flex:1 1 90px;min-height:38px;padding:8px}
.logs{background:#070a10;border:1px solid var(--line);border-radius:10px;padding:10px;height:60vh;overflow:auto;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;white-space:pre-wrap;word-break:break-all}
.chips{display:flex;gap:8px;flex-wrap:wrap}
.chips button.on{border-color:var(--acc);color:var(--acc)}
nav{position:fixed;bottom:0;left:0;right:0;z-index:5;background:rgba(15,20,30,.97);border-top:1px solid var(--line);display:flex;padding-bottom:env(safe-area-inset-bottom)}
nav button{flex:1;border:0;border-radius:0;background:transparent;color:var(--muted);min-height:60px;font-size:12.5px;padding:6px 2px}
nav button.on{color:var(--acc)}
nav button i{display:block;font-style:normal;font-size:19px;line-height:1.2}
.page{display:none}.page.on{display:block}
#toast{position:fixed;left:50%;bottom:86px;transform:translateX(-50%);background:#1f2a3d;border:1px solid var(--line);padding:10px 16px;border-radius:10px;display:none;z-index:9;max-width:90vw}
#login{position:fixed;inset:0;background:var(--bg);display:none;align-items:center;justify-content:center;z-index:20;padding:20px}
#login .card{width:100%;max-width:380px}
.screen-img{width:100%;border-radius:10px;border:1px solid var(--line);margin-top:10px;display:none}
.empty{color:var(--muted);text-align:center;padding:18px 6px}
</style>
</head>
<body>
<header>
  <span class="dot" id="hdr_dot"></span>
  <h1 id="hdr_title">Rejoin Tool</h1>
  <span class="badge" id="hdr_state">Connecting</span>
</header>

<main>
<section class="page on" id="p_home">
  <div class="card">
    <div class="status-big">
      <span class="dot" id="mon_dot"></span>
      <div style="flex:1">
        <div class="t" id="mon_title">Checking...</div>
        <div class="hint" id="mon_sub" style="margin:2px 0 0"></div>
      </div>
    </div>
    <div class="row">
      <button class="big ok" id="btn_start" onclick="monitor('start')">Start auto-rejoin</button>
      <button class="big err" id="btn_stop" onclick="monitor('stop')" style="display:none">Stop</button>
    </div>
    <div class="row" style="margin-top:8px">
      <button onclick="monitor('restart')" id="btn_restart">Restart</button>
      <button onclick="act('rejoin_instance','all')">Rejoin all</button>
    </div>
  </div>

  <div class="kpis">
    <div class="kpi"><b id="k_ingame">-</b><span>In game</span></div>
    <div class="kpi"><b id="k_queue">-</b><span>Accounts waiting</span></div>
    <div class="kpi"><b id="k_done">-</b><span>Done / dead</span></div>
    <div class="kpi"><b id="k_cpu">-</b><span>CPU</span></div>
    <div class="kpi"><b id="k_ram">-</b><span id="k_ram_sub">RAM</span></div>
  </div>

  <div class="card">
    <div class="row"><h2 style="margin:0">Clones (<span id="clone_count">0</span>)</h2><button style="flex:0 0 auto" onclick="scanClones()">Scan for clones</button></div>
    <div id="clones"></div>
  </div>
</section>

<section class="page" id="p_accounts">
  <div class="kpis">
    <div class="kpi"><b id="a_queue">-</b><span>Waiting</span></div>
    <div class="kpi"><b id="a_done">-</b><span>Done</span></div>
    <div class="kpi"><b id="a_dead">-</b><span>Dead</span></div>
  </div>
  <div class="card">
    <h2>Add accounts</h2>
    <div class="hint">One per line: a .ROBLOSECURITY cookie, or user:pass:cookie.</div>
    <textarea id="ck_box" placeholder="_|WARNING:-DO-NOT-SHARE-THIS..."></textarea>
    <div class="row" style="margin-top:10px">
      <button class="pri" onclick="addCookies()">Add</button>
      <button onclick="checkCookies()" id="btn_check">Check all and remove dead</button>
    </div>
  </div>
  <div class="card">
    <h2>Sorted accounts</h2>
    <div id="switched" class="hint">-</div>
  </div>
</section>

<section class="page" id="p_game">
  <div class="card">
    <h2>Game</h2>
    <div class="hint">Game ID, VIP server link or share link. Applies right away.</div>
    <label class="f">Clone</label>
    <select id="link_inst"><option value="all">All clones</option></select>
    <label class="f">Game ID or link</label>
    <input id="link_box" placeholder="2753915549 or https://www.roblox.com/share?code=...">
    <button class="pri" style="margin-top:10px;width:100%" onclick="setLinks()">Apply</button>
  </div>
  <div class="card">
    <h2>Profile settings</h2>
    <label class="f">Profile</label>
    <select id="prof_sel" onchange="renderProfile()"></select>
    <div id="prof_form"></div>
    <button class="pri" style="margin-top:12px;width:100%" onclick="saveProfile()">Save profile</button>
  </div>
  <div class="card" id="bf_card" style="display:none">
    <h2>Blox Fruits: switch account when</h2>
    <div class="row">
      <div class="grow"><label class="f">Level</label><input id="bf_level" type="number" min="0"></div>
      <div class="grow"><label class="f">Beli</label><input id="bf_beli" type="number" min="0"></div>
      <div class="grow"><label class="f">Fragments</label><input id="bf_frag" type="number" min="0"></div>
      <div class="grow"><label class="f">Race / version</label><input id="bf_race" placeholder="0, 4 or Cyborg V4"></div>
    </div>
    <div id="bf_checks" style="margin-top:8px"></div>
    <button class="pri" style="margin-top:12px;width:100%" onclick="saveBf()">Save</button>
  </div>
</section>

<section class="page" id="p_settings">
  <div class="card">
    <h2>General</h2>
    <div id="cfg_form"></div>
  </div>
  <div class="card">
    <h2>Discord</h2>
    <div id="cfg_discord"></div>
    <button style="margin-top:10px;width:100%" onclick="act('webhook_test')">Send test message</button>
  </div>
  <div class="card">
    <h2>Start on boot</h2>
    <div class="sw"><span>Open this panel when the phone starts<small id="boot_sub">Needs the Termux:Boot app, opened once.</small></span><input type="checkbox" id="boot_sw" onchange="setBoot(this.checked)"></div>
    <div class="sw"><span>Keep auto-rejoin running<small>Restarts it after a reboot or crash. Start and Stop on Home change this.</small></span><input type="checkbox" id="keep_sw" disabled></div>
  </div>
  <button class="pri big" onclick="saveConfig()">Save settings</button>
  <div class="card" style="margin-top:12px">
    <h2>Panel password</h2>
    <div class="hint">Stored in this browser. Change it on the phone with: rejoin web-setup --new-password</div>
    <button onclick="logout()" style="width:100%">Sign out of this browser</button>
  </div>
</section>

<section class="page" id="p_tools">
  <div class="card">
    <h2>Find clones</h2>
    <div class="hint">Adds new Roblox clones, removes uninstalled ones and copies the heartbeat script to your executor.</div>
    <label class="f">Profile for clones</label>
    <select id="scan_prof"></select>
    <label class="f">Game ID or link (optional)</label>
    <input id="scan_target" placeholder="Leave empty to keep current links">
    <button class="pri" style="margin-top:10px;width:100%" onclick="scanClones(true)">Scan now</button>
  </div>
  <div class="card">
    <h2>Arrange windows</h2>
    <div class="chips" id="layout_chips"></div>
    <div class="sw" style="margin-top:8px"><span>Arrange automatically</span><input type="checkbox" id="autosort_sw" onchange="setLayout(curLayout.mode,this.checked)"></div>
    <button style="width:100%;margin-top:6px" onclick="act('sort_tabs',null,{mode:curLayout.mode})">Arrange now</button>
  </div>
  <div class="card">
    <h2>Device</h2>
    <div class="row">
      <button onclick="toggleScreen()">Screenshot</button>
      <button onclick="act('clean_ram')">Free RAM</button>
      <button onclick="act('optimize_cloud')">Optimize cloud phone</button>
      <button onclick="act('sync_download')">Sync Download folder</button>
    </div>
    <img id="screen_img" class="screen-img" alt="Device screen">
  </div>
</section>

<section class="page" id="p_logs">
  <div class="card">
    <div class="row">
      <input id="log_filter" placeholder="Filter, for example 279 or clone1" oninput="renderLogs()">
      <button style="flex:0 0 auto" onclick="loadLogs()">Refresh</button>
    </div>
    <div class="logs" id="logs" style="margin-top:10px"></div>
  </div>
</section>
</main>

<nav>
  <button class="on" data-p="home"><i>&#8962;</i>Home</button>
  <button data-p="accounts"><i>&#9786;</i>Accounts</button>
  <button data-p="game"><i>&#9654;</i>Game</button>
  <button data-p="settings"><i>&#9881;</i>Settings</button>
  <button data-p="tools"><i>&#9874;</i>Tools</button>
  <button data-p="logs"><i>&#9776;</i>Logs</button>
</nav>

<div id="login">
  <div class="card">
    <h2>Panel password</h2>
    <div class="hint">Shown when you ran rejoin web-setup on the phone.</div>
    <input id="login_pw" type="password" autocomplete="current-password" onkeydown="if(event.key==='Enter')doLogin()">
    <button class="pri" style="width:100%;margin-top:10px" onclick="doLogin()">Open panel</button>
  </div>
</div>
<div id="toast"></div>

<script>
(() => {
  const p = new URLSearchParams(location.search);
  const qt = p.get('token');
  if (qt) {
    localStorage.setItem('rj_token', qt.trim());
    p.delete('token');
    const qs = p.toString();
    history.replaceState(null, '', location.pathname + (qs ? '?' + qs : ''));
  }
})();

const ST = {RUNNING:'In game',LAUNCHING:'Opening',WAITING_COOKIE:'Needs account',REJOINING:'Rejoining',ROTATING:'Switching account',PAUSED_CHALLENGE:'Paused (captcha)',RETIRED:'Retired',STOPPED:'Stopped',ERROR:'Error',IDLE:'Idle',DISABLED:'Off'};
const BF_BOOLS = ['god_human','sanguine_art','cursed_dual_katana','true_triple_katana','shark_anchor','skull_guitar','mirror_fractal','valkyrie_helm','pull_level'];
const BF_LABELS = {god_human:'Godhuman',sanguine_art:'Sanguine Art',cursed_dual_katana:'Cursed Dual Katana',true_triple_katana:'True Triple Katana',shark_anchor:'Shark Anchor',skull_guitar:'Skull Guitar',mirror_fractal:'Mirror Fractal',valkyrie_helm:'Valkyrie Helm',pull_level:'Lever pulled'};
const MODES = {left_to_right:'Left to right',horizontal_strip:'One row',grid:'Grid',tiny:'Small tiles'};
const CFG_LABELS = {
  device_name:['Device name','Shown in Discord messages'],
  stagger_launch_seconds:['Seconds between opening clones',''],
  auto_clean_ram_minutes:['Free RAM every N minutes','0 = off'],
  error_264_action:['On error 264 (same account in use)',''],
  auto_dismiss_anr:['Close "App not responding" dialogs',''],
  server_hop_on_disconnect:['Join another public server after a disconnect','Uses roproxy.com as a fallback, which receives your cookie'],
  kill_all_on_crash:['Restart all clones when one crashes',''],
  change_acc_cus:['Switch account when the game script says done','Username.txt / Completed-Username.txt'],
  change_acc_bf:['Blox Fruits account switching','Uses the rules on the Game page'],
  auto_block_accounts:['Block own accounts from each other','Stops clones landing in the same server'],
  download_hub_sync:['Sync with the Download folder','Picks up Download/cookie.txt'],
  stay_awake:['Keep screen awake',''],
};
const DISCORD_LABELS = {
  webhook:['Webhook URL','Main status messages'],
  webhook_change_url:['Account change webhook','Empty = use main'],
  webhook_alert_url:['Error and captcha webhook','Empty = use main'],
  webhook_ping:['Ping','For example <@123456> or @everyone'],
  webhook_interval_minutes:['Status message every N minutes','0 = off'],
  webhook_screenshot:['Attach a screenshot',''],
};
const PROF_LABELS = {
  rejoin_after_minutes:['Rejoin every N minutes','0 = only when disconnected'],
  rotate_after_minutes:['Switch account every N minutes','0 = off'],
  heartbeat_timeout:['Seconds without heartbeat before rejoin',''],
  launch_grace:['Seconds to wait after opening',''],
  max_rejoins_before_rotate:['Switch account after N failed rejoins','0 = off'],
  check_method:['How to check the game','hybrid = executor script + Roblox log; executor = script only; online = Roblox presence API'],
  when_no_cookies:['When no accounts are left',''],
  clear_cache_on_rejoin:['Clear cache on every rejoin',''],
  server_hop:['Join another public server on disconnect','Uses roproxy.com as a fallback, which receives your cookie'],
  fps_cap:['FPS cap','0 = no cap'],
  max_ram_mb:['Restart clone above N MB RAM','0 = off'],
};

let S = {status:null, settings:null};
let curLayout = {sort_tabs:true, mode:'left_to_right'};
let logLines = [];
let bfInit = false;

function esc(s){return String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');}
function toast(m){const t=document.getElementById('toast');t.textContent=m;t.style.display='block';clearTimeout(t._t);t._t=setTimeout(()=>t.style.display='none',3000);}
function fmtSec(s){s=Math.max(0,Math.round(s||0));const m=Math.floor(s/60);return m?`${m}m ${s%60}s`:`${s}s`;}
function hdrs(json){const h={};const t=localStorage.getItem('rj_token');if(t)h['Authorization']='Bearer '+t;if(json)h['Content-Type']='application/json';return h;}

async function api(path, body){
  const opt = body===undefined ? {headers:hdrs(false)} : {method:'POST',headers:hdrs(true),body:JSON.stringify(body)};
  const r = await fetch(path, opt);
  if(r.status===401){showLogin();throw new Error('unauthorized');}
  return r.json();
}
function showLogin(){document.getElementById('login').style.display='flex';}
function doLogin(){localStorage.setItem('rj_token',document.getElementById('login_pw').value.trim());document.getElementById('login').style.display='none';refresh();loadSettings();}
function logout(){localStorage.removeItem('rj_token');location.reload();}

async function act(action, instance, extra={}){
  try{
    const d = await api('/api/action', {action, instance, ...extra});
    toast(d.ok ? (d.message||'Done') : ('Failed: '+(d.error||'unknown')));
    setTimeout(refresh, 600);
    return d;
  }catch(e){}
}
async function monitor(kind){
  const b=['btn_start','btn_stop','btn_restart'].map(id=>document.getElementById(id));
  b.forEach(x=>x.disabled=true);
  toast(kind==='stop'?'Stopping...':'Starting...');
  await act('monitor_'+kind);
  b.forEach(x=>x.disabled=false);
  loadSettings();
}

document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{
  document.querySelectorAll('nav button').forEach(x=>x.classList.toggle('on',x===b));
  document.querySelectorAll('.page').forEach(p=>p.classList.toggle('on',p.id==='p_'+b.dataset.p));
  if(b.dataset.p==='logs') loadLogs();
  if(b.dataset.p==='game'||b.dataset.p==='settings'||b.dataset.p==='tools') loadSettings();
  window.scrollTo(0,0);
});

function renderClones(insts, alive){
  const box=document.getElementById('clones');
  document.getElementById('clone_count').textContent=insts.length;
  if(!insts.length){box.innerHTML='<div class="empty">No clones yet. Tap "Scan for clones".</div>';return;}
  box.innerHTML = insts.map(r=>{
    const st = r.enabled===false ? 'DISABLED' : (r.status||'IDLE');
    const meta = [r.package, r.profile_name?('profile '+r.profile_name):'', r.target?('game '+r.target):''].filter(Boolean).join(' · ');
    const info = [];
    if(alive && r.enabled!==false){
      info.push(`rejoins ${r.rejoin_count||0}`, `switches ${r.rotate_count||0}`);
      if(r.next_rejoin_in!=null) info.push(`next rejoin ${fmtSec(r.next_rejoin_in)}`);
      if(r.hb_age!=null) info.push(`heartbeat ${Math.round(r.hb_age)}s ago`);
      if(r.ram_mb!=null) info.push(`${Math.round(r.ram_mb)} MB`);
      if(r.last_error_code) info.push(`error ${r.last_error_code}`);
    }
    const n = esc(r.name);
    return `<div class="clone">
      <div class="top"><span class="nm">${n}</span><span class="badge ${esc(st)}">${esc(ST[st]||st)}</span></div>
      <div class="meta"><b style="color:var(--text)">${esc(r.username||'-')}</b> · ${esc(meta)}${info.length?'<br>'+esc(info.join(' · ')):''}${r.last_event?'<br>'+esc(r.last_event):''}</div>
      <div class="acts">
        <button onclick="act('rejoin_instance','${n}')" ${alive&&r.enabled!==false?'':'disabled'}>Rejoin</button>
        <button onclick="act('rotate_instance','${n}')" ${alive&&r.enabled!==false?'':'disabled'}>Next account</button>
        <button onclick="toggleClone('${n}',${r.enabled===false})">${r.enabled===false?'Turn on':'Turn off'}</button>
      </div></div>`;
  }).join('');
}

async function toggleClone(name, enable){
  try{
    const d = await api('/api/instances', {name, enabled:enable});
    toast(d.ok ? (enable?'Clone on':'Clone off') : ('Failed: '+(d.error||'')));
    refresh();
  }catch(e){}
}

async function refresh(){
  try{
    const d = await api('/api/status');
    if(!d.ok) return;
    S.status = d;
    const alive = !!d.daemon_alive, s=d.system||{}, c=d.counts||{};
    document.getElementById('hdr_dot').classList.toggle('on', alive);
    document.getElementById('hdr_state').textContent = alive?'Running':'Stopped';
    const dev = (d.config_summary||{}).device_name;
    document.getElementById('hdr_title').textContent = dev ? `Rejoin Tool · ${dev}` : 'Rejoin Tool';
    document.getElementById('mon_dot').classList.toggle('on', alive);
    document.getElementById('mon_title').textContent = alive ? 'Auto-rejoin is running' : 'Auto-rejoin is stopped';
    const insts = d.instances||[];
    const ingame = insts.filter(i=>i.status==='RUNNING').length;
    document.getElementById('mon_sub').textContent = alive ? `${ingame} of ${insts.filter(i=>i.enabled!==false).length} clones in game` : (insts.length ? 'Press Start to begin.' : 'Scan for clones first, then press Start.');
    const ctl = d.control!==false;
    document.getElementById('btn_start').style.display = (!alive && ctl)?'':'none';
    document.getElementById('btn_stop').style.display = (alive && ctl)?'':'none';
    document.getElementById('btn_restart').style.display = ctl?'':'none';

    document.getElementById('k_ingame').textContent = alive ? `${ingame}/${insts.length}` : '-';
    document.getElementById('k_queue').textContent = c.queue??0;
    document.getElementById('k_done').textContent = `${c.done??0} / ${c.dead??0}`;
    document.getElementById('k_cpu').textContent = `${Math.round(s.cpu_pct||0)}%`;
    document.getElementById('k_ram').textContent = `${Math.round(s.ram_pct||0)}%`;
    document.getElementById('k_ram_sub').textContent = `RAM ${Math.round(s.ram_used_mb||0)}/${Math.round(s.ram_total_mb||0)} MB`;
    document.getElementById('a_queue').textContent = c.queue??0;
    document.getElementById('a_done').textContent = c.done??0;
    document.getElementById('a_dead').textContent = c.dead??0;
    const sw = Object.entries(d.switched||{}).filter(([,v])=>v>0).map(([k,v])=>`${esc(k)}: <b>${v}</b>`).join(' · ');
    document.getElementById('switched').innerHTML = sw || 'None yet.';

    const cs = d.config_summary||{};
    if(typeof cs.sort_tabs==='boolean'){curLayout.sort_tabs=cs.sort_tabs;curLayout.mode=cs.tiny_sort_tabs?'tiny':(cs.sort_tabs_mode||'left_to_right');renderLayout();}

    renderClones(insts, alive);
    const sel=document.getElementById('link_inst'), prev=sel.value||'all';
    sel.innerHTML='<option value="all">All clones</option>'+insts.map(i=>`<option value="${esc(i.name)}">${esc(i.name)}</option>`).join('');
    if([...sel.options].some(o=>o.value===prev)) sel.value=prev;

    if(!bfInit && d.change_config){
      bfInit=true; const cc=d.change_config;
      document.getElementById('bf_level').value=cc.level||0;
      document.getElementById('bf_beli').value=cc.beli||0;
      document.getElementById('bf_frag').value=cc.fragment||0;
      document.getElementById('bf_race').value=cc.race_ver??'';
      document.getElementById('bf_checks').innerHTML=BF_BOOLS.map(k=>`<div class="sw"><span>${BF_LABELS[k]}</span><input type="checkbox" id="chk_${k}" ${cc[k]?'checked':''}></div>`).join('');
    }
  }catch(e){
    if(e.message!=='unauthorized'){document.getElementById('hdr_state').textContent='Offline';document.getElementById('hdr_dot').classList.remove('on');}
  }
}

function fieldHtml(prefix, key, kind, val, labels){
  const [lab, sub] = labels[key] || [key,''];
  const id = prefix+key;
  if(kind==='bool') return `<div class="sw"><span>${esc(lab)}${sub?`<small>${esc(sub)}</small>`:''}</span><input type="checkbox" id="${id}" ${val?'checked':''}></div>`;
  let input;
  if(Array.isArray(kind)) input = `<select id="${id}">${kind.map(o=>`<option ${o===val?'selected':''}>${esc(o)}</option>`).join('')}</select>`;
  else input = `<input id="${id}" ${kind==='num'?'type="number" min="0" step="any"':''} value="${esc(val??'')}">`;
  return `<label class="f">${esc(lab)}${sub?` <span style="opacity:.75">(${esc(sub)})</span>`:''}</label>${input}`;
}
function readField(prefix, key, kind){
  const el=document.getElementById(prefix+key); if(!el) return undefined;
  return kind==='bool' ? el.checked : el.value;
}

async function loadSettings(){
  try{
    const d = await api('/api/settings');
    if(!d.ok) return;
    S.settings = d;
    const f=d.config_fields, cfg=d.config;
    document.getElementById('cfg_form').innerHTML = Object.keys(CFG_LABELS).filter(k=>k in f).map(k=>fieldHtml('c_',k,f[k],cfg[k],CFG_LABELS)).join('');
    document.getElementById('cfg_discord').innerHTML = Object.keys(DISCORD_LABELS).filter(k=>k in f).map(k=>fieldHtml('c_',k,f[k],cfg[k],DISCORD_LABELS)).join('');
    document.getElementById('boot_sw').checked = d.boot_mode==='panel';
    document.getElementById('boot_sub').textContent = d.boot_mode==='run' ? 'Currently starts auto-rejoin directly (old setup). Turn on to start this panel instead.' : 'Needs the Termux:Boot app, opened once.';
    document.getElementById('keep_sw').checked = !!d.monitor_keep_running;
    document.getElementById('bf_card').style.display = cfg.change_acc_bf ? '' : 'none';
    const opts = d.profiles.map(p=>`<option>${esc(p)}</option>`).join('');
    for(const id of ['prof_sel','scan_prof']){
      const el=document.getElementById(id), prev=el.value;
      el.innerHTML=opts;
      if(d.profiles.includes(prev)) el.value=prev;
      else if(id==='scan_prof' && d.instances.length && d.profiles.includes(d.instances[0].profile)) el.value=d.instances[0].profile;
    }
    renderProfile();
  }catch(e){}
}
function renderProfile(){
  const d=S.settings; if(!d) return;
  const name=document.getElementById('prof_sel').value;
  const p=(d.profile_values||{})[name]||{};
  document.getElementById('prof_form').innerHTML = Object.keys(d.profile_fields).map(k=>fieldHtml('p_',k,d.profile_fields[k],p[k],PROF_LABELS)).join('');
}
async function saveProfile(){
  const d=S.settings; if(!d) return;
  const name=document.getElementById('prof_sel').value, fields={};
  for(const k of Object.keys(d.profile_fields)) fields[k]=readField('p_',k,d.profile_fields[k]);
  const r = await api('/api/profile',{name,fields});
  toast(r.ok?'Profile saved':'Failed: '+(r.error||''));
  loadSettings();
}
async function saveConfig(){
  const d=S.settings; if(!d) return;
  const out={};
  for(const k of Object.keys(d.config_fields)){const v=readField('c_',k,d.config_fields[k]); if(v!==undefined) out[k]=v;}
  const r = await api('/api/settings',{config:out});
  toast(r.ok?'Settings saved':'Failed: '+(r.error||''));
  loadSettings(); refresh();
}
async function setBoot(on){ await act(on?'boot_enable':'boot_disable'); loadSettings(); }

async function addCookies(){
  const box=document.getElementById('ck_box'); const text=box.value.trim();
  if(!text){toast('Paste at least one cookie');return;}
  try{const d=await api('/api/cookies',{text}); if(d.ok){toast(`Added ${d.added}`);box.value='';refresh();}}catch(e){}
}
async function checkCookies(){
  const b=document.getElementById('btn_check'); b.disabled=true; b.textContent='Checking...';
  const d=await act('validate_cookies');
  b.disabled=false; b.textContent='Check all and remove dead';
  if(d&&d.ok&&d.result){const r=d.result;toast(`OK ${r.ok} · dead ${r.dead} · captcha ${r.challenge} · error ${r.error}`);}
}
async function setLinks(){
  const target=document.getElementById('link_box').value.trim(), instance=document.getElementById('link_inst').value;
  try{const d=await api('/api/links',{instance,target}); toast(d.ok?`Updated ${d.updated} clone(s)`:'Failed');refresh();}catch(e){}
}
async function saveBf(){
  const body={level:+document.getElementById('bf_level').value||0,beli:+document.getElementById('bf_beli').value||0,fragment:+document.getElementById('bf_frag').value||0};
  const race=document.getElementById('bf_race').value.trim(); body.race_ver = /^\d+$/.test(race)?+race:race;
  for(const k of BF_BOOLS){const el=document.getElementById('chk_'+k); if(el) body[k]=el.checked;}
  try{const d=await api('/api/change-config',body); toast(d.ok?'Saved':'Failed');}catch(e){}
}
async function scanClones(fromTools){
  const extra = fromTools ? {profile:document.getElementById('scan_prof').value, target:document.getElementById('scan_target').value.trim()} : {};
  toast('Scanning...');
  const d = await act('detect_clones', null, extra);
  if(d&&d.ok) toast(`Found ${d.packages.length} clone(s)`);
  else if(d&&d.error==='no_roblox_packages') toast('No Roblox apps found on this device');
  loadSettings();
}
function renderLayout(){
  document.getElementById('layout_chips').innerHTML = Object.entries(MODES).map(([k,v])=>`<button class="${k===curLayout.mode?'on':''}" onclick="setLayout('${k}',curLayout.sort_tabs)">${v}</button>`).join('');
  document.getElementById('autosort_sw').checked = !!curLayout.sort_tabs;
}
async function setLayout(mode, on){
  const d=await act('set_tab_layout',null,{mode,sort_tabs:on});
  if(d&&d.ok){curLayout={mode:d.mode,sort_tabs:d.sort_tabs};renderLayout();}
}
async function toggleScreen(){
  const img=document.getElementById('screen_img');
  try{
    const r=await fetch('/api/screenshot.png?ts='+Date.now(),{headers:hdrs(false)});
    if(!r.ok){toast('Screenshot not available');return;}
    if(img.src) URL.revokeObjectURL(img.src);
    img.src=URL.createObjectURL(await r.blob()); img.style.display='block';
  }catch(e){}
}
async function loadLogs(){
  try{const d=await api('/api/logs'); logLines=d.lines||[]; renderLogs();}catch(e){}
}
function renderLogs(){
  const q=document.getElementById('log_filter').value.trim().toLowerCase();
  const el=document.getElementById('logs');
  const rows=q?logLines.filter(l=>l.toLowerCase().includes(q)):logLines;
  el.textContent = rows.join('\n') || 'No log lines yet.';
  el.scrollTop = el.scrollHeight;
}

renderLayout();
refresh(); loadSettings();
setInterval(refresh, 3000);
setInterval(()=>{ if(document.getElementById('p_logs').classList.contains('on')) loadLogs(); }, 5000);
</script>
</body>
</html>
"""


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
                    body = WEB_UI_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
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
