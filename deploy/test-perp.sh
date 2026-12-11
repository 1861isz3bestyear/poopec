#!/bin/sh
# Manually exercise the configured Bybit Demo contract.
set -eu
project="$HOME/.local/share/poopec/project"
config="$HOME/.config/poopec"
case "${1:-}" in
    poopec) envfile=demo.env; state="$HOME/.local/state"; fallback=BTCUSDC ;;
    poopec-doge) envfile=doge.env; state="$HOME/.local/state/poopec-doge"; fallback=DOGEUSDT ;;
    *) echo "Usage: sh deploy/test-perp.sh poopec|poopec-doge" >&2; exit 2 ;;
esac
unit="$1.service"
# Serialize stop/start and test invocations for this deployment.
exec 9>"$config/manual-perp.lock"
flock -n 9 || exit 1
if systemctl --user is-active --quiet "$unit"; then
    systemctl --user stop "$unit"
    trap 'systemctl --user start "$unit"' EXIT
fi
systemd-run --user --wait --pipe --collect \
    -p "WorkingDirectory=$project" \
    -p "EnvironmentFile=$config/$envfile" \
    -p "EnvironmentFile=-$config/account.env" \
    --setenv="POOPEC_EXECUTION_PAIR=$fallback" --setenv="XDG_STATE_HOME=$state" \
    "$project/.venv/bin/python" -m poopec.manual_perp
