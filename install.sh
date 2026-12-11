#!/bin/sh
# Bootstrap uv and the locked application before installing user services.
set -eu

install_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
project_dir="$install_dir"

if command -v uv >/dev/null 2>&1; then
    uv_bin=$(command -v uv)
elif [ -x "$HOME/.local/bin/uv" ]; then
    uv_bin="$HOME/.local/bin/uv"
else
    if ! command -v curl >/dev/null 2>&1; then
        echo 'curl is required: sudo apt-get install -y ca-certificates curl' >&2
        exit 1
    fi
    installer=$(mktemp)
    trap 'rm -f "$installer"' EXIT HUP INT TERM
    # Download first so a failed request cannot be hidden by a successful sh.
    curl --proto '=https' --tlsv1.2 -LsSf \
        https://astral.sh/uv/0.13.7/install.sh -o "$installer"
    UV_UNMANAGED_INSTALL="$HOME/.local/bin" sh "$installer"
    uv_bin="$HOME/.local/bin/uv"
    "$uv_bin" --version
    rm -f "$installer"
    trap - EXIT HUP INT TERM
fi

"$uv_bin" sync --locked --project "$project_dir"

mode=${1:-observe}
case "$mode" in
    observe|trade) ;;
    *) echo "Usage: sh install.sh [observe|trade]" >&2; exit 2 ;;
esac
if [ "$mode" = trade ] && [ ! -r "$HOME/.config/poopec/demo.env" ]; then
    echo "Configure ~/.config/poopec/demo.env before installing trade mode" >&2
    exit 1
fi

unit_dir="$HOME/.config/systemd/user"
app_dir="$HOME/.local/share/poopec"
mkdir -p "$unit_dir" "$app_dir"
ln -sfnT "$project_dir" "$app_dir/project"
cat > "$unit_dir/poopec.service" <<EOF
[Unit]
Description=poopec BTCUSDT oscillator service
After=network-online.target

[Service]
WorkingDirectory=%h/.local/share/poopec/project
ExecStart="%h/.local/share/poopec/project/.venv/bin/poopec" $mode --loop
Restart=on-failure
RestartSec=30
EOF
if [ "$mode" = trade ]; then
    cat >> "$unit_dir/poopec.service" <<'EOF'
EnvironmentFile=%h/.config/poopec/demo.env
EnvironmentFile=-%h/.config/poopec/account.env
EOF
fi
cat >> "$unit_dir/poopec.service" <<'EOF'

[Install]
WantedBy=default.target
EOF
# The existing BTC service keeps its original journal and environment.
config_dir="$HOME/.config/poopec"
mkdir -p "$config_dir"
# Existing single-instance installs keep working until a shared account is set up.
if [ "$mode" = trade ] && [ ! -e "$config_dir/account.env" ]; then
    (umask 077; set -C; sed -n '/^BYBIT_API_KEY=/p; /^BYBIT_API_SECRET=/p' "$config_dir/demo.env" > "$config_dir/account.env")
fi
if [ ! -e "$config_dir/doge.env" ]; then
    (umask 077; set -C; sed '/^BYBIT_API_/d; s/^POOPEC_EXECUTION_PAIR=.*/POOPEC_EXECUTION_PAIR=DOGEUSDT/' "$project_dir/demo.env.example" > "$config_dir/doge.env")
fi
cat > "$unit_dir/poopec-doge.service" <<'EOF'
[Unit]
Description=poopec DOGEUSDT demo trader
After=network-online.target

[Service]
WorkingDirectory=%h/.local/share/poopec/project
Environment=POOPEC_EXECUTION_PAIR=DOGEUSDT
EnvironmentFile=%h/.config/poopec/doge.env
EnvironmentFile=%h/.config/poopec/account.env
ExecStart=/usr/bin/env XDG_STATE_HOME=%h/.local/state/poopec-doge "%h/.local/share/poopec/project/.venv/bin/poopec" trade --loop
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable poopec.service
systemctl --user restart poopec.service
systemctl --user try-restart poopec-doge.service
