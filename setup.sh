#!/data/data/com.termux/files/usr/bin/env bash

_rj_setup() {
    local DEFAULT_REPO="https://github.com/somethinghereok/rejoin_tool.git"
    local REPO_URL="${REPO_URL:-$DEFAULT_REPO}"
    local BRANCH="${BRANCH:-main}"
    local TERMUX_PREFIX="/data/data/com.termux/files/usr"
    local TERMUX_HOME="/data/data/com.termux/files/home"
    local INSTALL_DIR="${INSTALL_DIR:-$TERMUX_HOME/rejoin_tool}"
    local BIN="$TERMUX_PREFIX/bin"

    if [ "$(id -u)" = "0" ]; then
        echo "[!] Hãy chạy setup trong Termux thường (KHÔNG dùng su). Tool sẽ tự xin root khi cần."
        return 1
    fi
    cd "$TERMUX_HOME" || return 1

    if [ -z "$SKIP_STORAGE" ] && [ ! -d "$TERMUX_HOME/storage/shared" ] && command -v termux-setup-storage >/dev/null 2>&1; then
        echo "[*] Xin quyền bộ nhớ — hãy bấm 'Cho phép' nếu Android hỏi..."
        termux-setup-storage
        sleep 3
    fi

    echo "[*] Cập nhật Termux packages..."
    yes | pkg update -y >/dev/null 2>&1 || echo "[!] pkg update lỗi (thử 'termux-change-repo' nếu mirror chậm)."
    if [ -z "$SKIP_UPGRADE" ]; then
        yes | pkg upgrade -y -o Dpkg::Options::=--force-confold >/dev/null 2>&1 || echo "[!] pkg upgrade lỗi, tiếp tục..."
    fi
    local need=()
    command -v python >/dev/null 2>&1 || need+=(python)
    command -v git    >/dev/null 2>&1 || need+=(git)
    command -v curl   >/dev/null 2>&1 || need+=(curl)
    command -v pkill  >/dev/null 2>&1 || need+=(procps)
    if [ "${#need[@]}" -gt 0 ]; then
        echo "[*] Cài: ${need[*]}"
        yes | pkg install -y "${need[@]}" || { echo "[!] Không cài được: ${need[*]}"; return 1; }
    fi

    if [ -d "$INSTALL_DIR/.git" ]; then
        echo "[*] Cập nhật repo $INSTALL_DIR ..."
        git -C "$INSTALL_DIR" config core.fileMode false
        git -C "$INSTALL_DIR" pull --ff-only || echo "[!] Bỏ qua git pull (có thay đổi local?)."
    elif [ -f "$INSTALL_DIR/main.py" ]; then
        echo "[*] Dùng mã nguồn local có sẵn: $INSTALL_DIR"
    else
        if [[ "$REPO_URL" == *"YOUR_USER"* ]]; then
            echo "[!] Chưa cấu hình REPO_URL (vẫn là YOUR_USER) và không có bản local tại $INSTALL_DIR."
            echo "    Chạy lại với: REPO_URL=https://github.com/<user>/rejoin_tool.git . <(curl -sL <link setup.sh>)"
            return 1
        fi
        echo "[*] Clone $REPO_URL ($BRANCH) -> $INSTALL_DIR ..."
        git clone --depth 1 --single-branch --no-tags --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR" \
            || { echo "[!] git clone thất bại."; return 1; }
    fi

    if ! python -c "import requests, rich" >/dev/null 2>&1; then
        echo "[*] Cài Python packages (requests, rich)..."
        pip install -q -r "$INSTALL_DIR/requirements.txt" 2>/dev/null || pip install -q requests rich \
            || { echo "[!] pip install thất bại."; return 1; }
    fi

    mkdir -p "$INSTALL_DIR/logs"
    chmod 755 "$INSTALL_DIR/rejoin" "$INSTALL_DIR/setup.sh" 2>/dev/null
    cat > "$BIN/rejoin" <<EOF
#!/data/data/com.termux/files/usr/bin/env bash
exec "$INSTALL_DIR/rejoin" "\$@"
EOF
    chmod 755 "$BIN/rejoin"

    stty echo 2>/dev/null
    stty sane 2>/dev/null
    echo ""
    if su -c id 2>/dev/null | grep -q "uid=0"; then
        local ws_args="--profile $(printf '%q' "${RJ_PROFILE:-default}")"
        [ -n "$RJ_TARGET" ] && ws_args="$ws_args --target $(printf '%q' "$RJ_TARGET")"
        [ -n "$RJ_LAN" ] && ws_args="$ws_args --lan"
        su -c "export PATH=\$PATH:$TERMUX_PREFIX/bin && export TERM=xterm-256color && export TMPDIR=$TERMUX_PREFIX/tmp && export LD_LIBRARY_PATH=$TERMUX_PREFIX/lib && $INSTALL_DIR/rejoin web-setup $ws_args" \
            || echo "[!] Web setup failed. Run it again with: rejoin commands"
    else
        echo "[!] No root (su). Grant root to Termux in Magisk, then run the 'Web setup' command from: rejoin commands"
    fi
    echo ""
    echo "[+] Done. Open the link above in a browser to control everything."
}

_rj_setup
unset -f _rj_setup
