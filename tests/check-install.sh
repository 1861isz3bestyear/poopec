#!/bin/sh
# Exercise the installer without starting a service or contacting an exchange.
set -eu
project=$(pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
export HOME="$scratch/home"
mkdir -p "$HOME" "$scratch/bin"
cat > "$scratch/bin/systemctl" <<'STUB'
#!/bin/sh
echo "$*" >> "$HOME/systemctl.log"
STUB
chmod +x "$scratch/bin/systemctl"
export PATH="$scratch/bin:$HOME/.local/bin:$PATH"
cd "$scratch"
sh "$project/install.sh" observe
unit="$HOME/.config/systemd/user/poopec.service"
grep -F 'observe --loop' "$unit"
"$HOME/.local/share/poopec/project/.venv/bin/poopec" --help
if sh "$project/install.sh" trade; then
    echo 'Trade installation unexpectedly accepted a missing configuration' >&2
    exit 1
fi
grep -F 'observe --loop' "$unit"
mkdir -p "$HOME/.config/poopec"
printf '%s\n' BYBIT_API_KEY=test BYBIT_API_SECRET=secret POOPEC_STOP_PCT=2 > "$HOME/.config/poopec/demo.env"
sh "$project/install.sh" trade
grep -F 'trade --loop' "$unit"
grep -Fx 'EnvironmentFile=%h/.config/poopec/demo.env' "$unit"
grep -Fx -- '--user restart poopec.service' "$HOME/systemctl.log"
test "$(wc -l < "$HOME/.config/poopec/account.env")" -eq 2
grep -qx 'BYBIT_API_KEY=test' "$HOME/.config/poopec/account.env"
grep -qx 'BYBIT_API_SECRET=secret' "$HOME/.config/poopec/account.env"
test "$(stat -c %a "$HOME/.config/poopec/account.env")" = 600
grep -Fx 'EnvironmentFile=%h/.config/poopec/account.env' "$HOME/.config/systemd/user/poopec-doge.service"
cd "$project"
uv run --locked python -m unittest discover -s tests -v
