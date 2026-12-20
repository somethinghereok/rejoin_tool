#!/data/data/com.termux/files/usr/bin/bash

TERMUX_PREFIX="/data/data/com.termux/files/usr"
TERMUX_HOME="/data/data/com.termux/files/home"
RJ_DIR="$TERMUX_HOME/rejoin_tool"

export PATH="$TERMUX_PREFIX/bin:$PATH"
export TERM="xterm-256color"
export TMPDIR="$TERMUX_PREFIX/tmp"
export LD_LIBRARY_PATH="$TERMUX_PREFIX/lib"

termux-wake-lock 2>/dev/null || true

sleep 15

if [ -f "$RJ_DIR/rejoin" ]; then
    "$RJ_DIR/rejoin" daemon start --web > "$TERMUX_HOME/boot_rejoin.log" 2>&1
fi
