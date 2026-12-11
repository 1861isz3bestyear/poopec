#!/bin/sh
# Use a local Git remote and an isolated user directory for the systemd calls.
set -eu
project=$(pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
export HOME="$scratch/home" GIT_AUTHOR_NAME=CI GIT_AUTHOR_EMAIL=ci@example.invalid
export GIT_COMMITTER_NAME=CI GIT_COMMITTER_EMAIL=ci@example.invalid
mkdir -p "$HOME" "$scratch/bin" "$scratch/upstream"
printf '#!/bin/sh\nexit 0\n' > "$scratch/bin/systemctl"
chmod +x "$scratch/bin/systemctl"
export PATH="$scratch/bin:$PATH"
cd "$scratch/upstream"
cp -r "$project/demo.env.example" "$project/deploy" "$project/install.sh" "$project/poopec" "$project/pyproject.toml" "$project/uv.lock" "$project/.python-version" .
mkdir tests
cp "$project/tests/test_bot.py" tests/
git init -q -b master
git add .
git commit -qm initial
git clone -q . "$scratch/vps"
sh "$scratch/vps/deploy/auto.sh" observe
export PATH="$HOME/.local/bin:$PATH"
git commit --allow-empty -qm release
sh "$scratch/vps/deploy/update.sh"
active=$(readlink -f "$HOME/.local/share/poopec/project")
test "$(git -C "$active" rev-parse HEAD)" = "$(git rev-parse HEAD)"
sh "$active/deploy/update.sh"
test "$active" = "$(readlink -f "$HOME/.local/share/poopec/project")"
echo 'raise RuntimeError("broken release")' > tests/test_broken.py
git add tests
git commit -qm broken
if sh "$active/deploy/update.sh"; then exit 1; fi
test "$active" = "$(readlink -f "$HOME/.local/share/poopec/project")"
