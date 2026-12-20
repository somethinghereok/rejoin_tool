# Rejoin Tool

Keeps Roblox clients in game on rooted Android phones and cloud phones (UgPhone, Redfinger, VMOS, VPhone). It watches every Roblox clone, rejoins when one disconnects, freezes or crashes, and can rotate accounts from a cookie queue.

Runs in Termux. Pure Python, no compiled parts, no license server.

## Features

- **Auto-rejoin** for many clones at once (`com.roblox*`, `free.noka*`, `com.delta*`, `vip.*`, App Cloner, Roblox VNG).
- **Three ways to detect a problem:** a Lua heartbeat from your executor, the Roblox client log (error codes 264, 267, 268, 273, 277, 279, 524, 529), and the Roblox presence API as a fallback.
- **Freeze and crash recovery:** closes "App not responding" dialogs and restarts the clone. Clears cache on error 268.
- **Account rotation:** takes the next cookie from the queue when an account is done or dies.
- **Cookie checker:** sorts cookies into ok, expired, banned, deleted, warning, captcha and Face ID.
- **Web panel** on `127.0.0.1:8787` with token login: status, CPU/RAM, rejoin, rotate, stop, paste cookies.
- **Drop folder:** put cookies in `/storage/emulated/0/Download/cookie.txt` and the tool picks them up.
- **Cloud phone tuning:** turns off animations, exempts clones from battery saving, caps FPS and lowers graphics.
- **Discord webhooks** for status, account changes and errors (optional).
- **Starts on boot** with Termux:Boot (optional).

## Requirements

- Rooted Android (Magisk or KernelSU), or a rooted cloud phone.
- [Termux](https://github.com/termux/termux-app/releases) from GitHub or F-Droid. The Play Store version is outdated.
- One or more Roblox apps or clones installed.
- Optional: an executor with an autoexecute folder, for the heartbeat script.
- Optional: [Termux:Boot](https://f-droid.org/packages/com.termux.boot/), to start on boot.

## Install

Open Termux as a normal user (do not type `su`) and run:

```bash
. <(curl -sL https://raw.githubusercontent.com/somethinghereok/rejoin_tool/main/setup.sh)
```

Allow storage access when Android asks, and allow root when Magisk asks.

Setup installs Python, git and the `requests` and `rich` packages, clones this repo to `~/rejoin_tool`, adds the `rejoin` command, and finds your Roblox clones.

Options go before the `.`:

| Variable | Effect |
|---|---|
| `RJ_TARGET=2753915549` | Game ID or VIP link to set on every clone |
| `RJ_PROFILE=blox_fruits` | Profile to use (default: `default`) |
| `SKIP_UPGRADE=1` | Skip `pkg upgrade` |
| `SKIP_STORAGE=1` | Skip the storage permission prompt |

Example:

```bash
RJ_TARGET=2753915549 SKIP_UPGRADE=1 . <(curl -sL https://raw.githubusercontent.com/somethinghereok/rejoin_tool/main/setup.sh)
```

## Quick start

1. Add accounts:

   ```bash
   rejoin cookies add -f /sdcard/Download/cookie.txt
   rejoin cookies validate --clean
   ```

2. Start the tool as root. This opens the menu:

   ```bash
   su -c "export PATH=\$PATH:/data/data/com.termux/files/usr/bin && export TERM=xterm-256color && export TMPDIR=/data/data/com.termux/files/usr/tmp && export LD_LIBRARY_PATH=/data/data/com.termux/files/usr/lib && /data/data/com.termux/files/home/rejoin_tool/rejoin"
   ```

   To skip the menu and start rejoining, add `run --dashboard` after `rejoin` inside the quotes. Add `--web` to also start the web panel.

3. Optional, start on boot:

   ```bash
   rejoin boot enable
   ```

Run `rejoin commands` to print these commands again.

## Commands

| Command | What it does |
|---|---|
| `rejoin` | Interactive menu |
| `rejoin run [--dashboard] [--web]` | Start monitoring and rejoining |
| `rejoin daemon start\|stop\|status\|attach` | Run in the background |
| `rejoin quick-setup <game>` | Find clones, set the game, deploy Lua scripts |
| `rejoin detect --add` | Find new Roblox clones |
| `rejoin links` | Set a game or VIP link per clone |
| `rejoin status` | Clones, daemon, system and cookie queue |
| `rejoin config` | Settings table |
| `rejoin cookies add\|list\|validate\|switched` | Manage the cookie queue |
| `rejoin login <cookie>` / `rejoin logout` | Log a clone in or out |
| `rejoin rotate` | Switch to the next account now |
| `rejoin web start\|status\|url` | Web panel |
| `rejoin hub status\|sync\|import-shouko` | Download-folder sync |
| `rejoin logs` | Roblox client log and error codes |
| `rejoin optimize --cloud-tune --fps 15` | Tune a cloud phone |
| `rejoin tabs` | Arrange Roblox windows |
| `rejoin profile` | Game profiles |
| `rejoin change-config show\|edit\|set` | Blox Fruits account-change rules |
| `rejoin webhook-test` | Send a test Discord message |
| `rejoin boot enable\|disable\|status` | Start on boot |

Add `--help` to any command for its options.

## Profiles

Profiles in `profiles/` set the game, timers and rotation rules:

- `default.json`: general use.
- `blox_fruits.json`: Blox Fruits, with level and race based account changes (see `config-change.json`).
- `example_custom.json`: template for your own game. `HUONG_DAN_CUSTOM_CHANGE_ACCOUNT.md` explains the Lua side.

## Files

| Path | Contents |
|---|---|
| `~/rejoin_tool/config.json` | Settings (created on first run) |
| `~/rejoin_tool/logs/` | Tool logs |
| `/storage/emulated/0/Download/cookie.txt` | Drop new cookies here |
| `/storage/emulated/0/Download/RejoinTool/` | Finished, dead and switched accounts |

## Stop

```bash
su -c "pkill -f '/data/data/com.termux/files/home/rejoin_tool/[m]ain.py'"
rejoin boot disable
```

## Update

```bash
git -C ~/rejoin_tool pull
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `pkg update` is slow or fails | Run `termux-change-repo`, pick another mirror, run setup again |
| No root | Grant root to Termux in Magisk, then run `rejoin quick-setup <game>` |
| `No Roblox/Executor packages detected` | Install a Roblox clone, then run `rejoin quick-setup` again |
| Does not start on boot | Open Termux:Boot once and turn off battery optimization for Termux and Termux:Boot |
| `Permission denied` in `~/rejoin_tool` | Run setup again |

## Security notes

- Cookies are full logins. Keep `config.json` and your cookie files private.
- If a Roblox API call fails, the tool retries through `roproxy.com`, a third-party proxy, and sends the cookie with it. Leave `server_hop_on_disconnect` off to reduce how often this happens.
- The web panel only listens on `127.0.0.1`. Do not expose it to the internet.

## Disclaimer

Automating Roblox accounts breaks the Roblox Terms of Use and can get accounts banned. Use at your own risk.
