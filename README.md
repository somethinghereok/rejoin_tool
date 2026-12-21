# Rejoin Tool

Keeps Roblox clients in game on rooted Android phones and cloud phones (UgPhone, Redfinger, VMOS, VPhone). It watches every Roblox clone, rejoins when one disconnects, freezes or crashes, and can rotate accounts from a cookie queue.

Runs in Termux. Pure Python, no compiled parts, no license server.

## Features

- **Auto-rejoin** for many clones at once (`com.roblox*`, `free.noka*`, `com.delta*`, `vip.*`, App Cloner, Roblox VNG).
- **Three ways to detect a problem:** a Lua heartbeat from your executor, the Roblox client log (error codes 264, 267, 268, 273, 277, 279, 524, 529), and the Roblox presence API as a fallback.
- **Freeze and crash recovery:** closes "App not responding" dialogs and restarts the clone. Clears cache on error 268.
- **Account rotation:** takes the next cookie from the queue when an account is done or dies.
- **Cookie checker:** sorts cookies into ok, expired, banned, deleted, warning, captcha and Face ID.
- **Web panel** on port 8787: set up once in Termux, then control everything from a browser on the phone or your PC.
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

Allow storage access when Android asks, and allow root when Magisk asks. Setup asks whether other devices on your Wi-Fi may open the panel, then prints a link like this:

```
On this device:  http://127.0.0.1:8787/?token=Ab3dE...
Other devices:   http://192.168.1.20:8787/?token=Ab3dE...
Password:        Ab3dE...
```

Open the link in a browser. That's the last Termux step: everything else is in the web panel.

Options go before the `.`:

| Variable | Effect |
|---|---|
| `RJ_TARGET=2753915549` | Game ID or VIP link to set on every clone |
| `RJ_PROFILE=blox_fruits` | Profile to use (default: `default`) |
| `RJ_LAN=1` | Let other devices on the network open the panel, without asking |
| `SKIP_UPGRADE=1` | Skip `pkg upgrade` |
| `SKIP_STORAGE=1` | Skip the storage permission prompt |

Example:

```bash
RJ_TARGET=2753915549 RJ_LAN=1 . <(curl -sL https://raw.githubusercontent.com/somethinghereok/rejoin_tool/main/setup.sh)
```

## Web panel

| Page | What you can do |
|---|---|
| Home | Start, stop or restart auto-rejoin. See every clone, its account and status. Rejoin, switch account, or turn a clone on or off. |
| Accounts | Paste cookies. Check them all and remove dead ones. See waiting, done, dead and sorted counts. |
| Game | Set the game or VIP link for all clones or one. Edit profile timers. |
| Settings | General options, Discord webhooks, start on boot. |
| Device | Scan for clones, arrange windows, screenshot, free RAM, tune a cloud phone. |
| Logs | Live log with a filter. |

When you press Start, the panel keeps auto-rejoin running, and restarts it after a crash or reboot. Press Stop to turn that off.

The panel starts on boot through [Termux:Boot](https://f-droid.org/packages/com.termux.boot/). Open that app once after installing it.

Forgot the link or password? Run the web setup again. Get a new password with `--new-password`:

```bash
su -c "export PATH=\$PATH:/data/data/com.termux/files/usr/bin && /data/data/com.termux/files/home/rejoin_tool/rejoin web-setup --new-password"
```

## One panel for many emulators (PC hub)

Running several LDPlayer instances? Run the hub on the PC that runs LDPlayer, and control every instance from one link.

1. Run setup in each instance's Termux as above.
2. In LDPlayer, turn on ADB debugging for each instance (Settings, Other settings, ADB debugging: Open local connection).
3. On that PC, install Python (`winget install Python.Python.3.12`), download this repo, and double-click `hub.bat`.
4. Open the link it prints. Allow Python through the Windows firewall if you want to open it from another device.

The hub finds every instance through adb, reads each panel password by itself, and lists them on the **All devices** page: start or stop one or all, set one game everywhere, or open any device for the full panel. It checks for new instances every 20 seconds. Its own password is in `hub.json`.

Other phones can be added by hand in `hub.json`:

```json
"devices": [{"name": "My phone", "url": "http://192.168.1.20:8787", "token": "phone password"}]
```

## Commands

| Command | What it does |
|---|---|
| `rejoin web-setup` | One-time setup for the web panel (as root) |
| `rejoin panel` | Run the web panel in the foreground |
| `rejoin` | Interactive terminal menu |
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

You don't need these if you use the web panel. Add `--help` to any command for its options.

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

Press Stop in the web panel. To stop the panel too:

```bash
su -c "pkill -f '/data/data/com.termux/files/home/rejoin_tool/[m]ain.py'"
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
- The panel always needs its password. With network access on, anyone on your Wi-Fi who has the link can control the tool. Never forward the port to the internet.

## Disclaimer

Automating Roblox accounts breaks the Roblox Terms of Use and can get accounts banned. Use at your own risk.
