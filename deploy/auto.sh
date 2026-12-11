#!/bin/sh
# Install as the same Debian user who runs poopec.service.
set -eu
project=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
app="$HOME/.local/share/poopec"
units="$HOME/.config/systemd/user"

case ${1:-} in
    trade|observe) mode=$1 ;;
    *) echo "Usage: sh deploy/auto.sh observe|trade" >&2; exit 2 ;;
esac
branch=$(git -C "$project" branch --show-current)
case "$branch" in
    master|dev) ;;
    *) echo 'Start from a master or dev checkout' >&2; exit 1 ;;
esac
test -z "$(git -C "$project" status --porcelain --untracked-files=no)" || {
    echo 'Commit or discard tracked changes before setup' >&2; exit 1;
}
git -C "$project" pull --ff-only origin "$branch"
test "$(git -C "$project" rev-parse HEAD)" = "$(git -C "$project" rev-parse FETCH_HEAD)"
sh "$project/install.sh" "$mode"
ln -sfnT "$project" "$app/source"
printf '%s\n' "$mode" > "$app/deploy-mode"
printf '%s\n' "$branch" > "$app/deploy-branch"
cat > "$units/poopec-update.service" <<'UNIT'
[Unit]
Description=Deploy poopec updates

[Service]
Type=oneshot
Environment=GIT_TERMINAL_PROMPT=0
ExecStart=/bin/sh "%h/.local/share/poopec/project/deploy/update.sh"
UNIT
cat > "$units/poopec-update.timer" <<'UNIT'
[Unit]
Description=Check for poopec releases every five minutes

[Timer]
OnStartupSec=1min
OnUnitInactiveSec=5min

[Install]
WantedBy=timers.target
UNIT
systemctl --user daemon-reload
systemctl --user enable --now poopec-update.timer
