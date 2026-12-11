#!/bin/sh
set -eu
app="$HOME/.local/share/poopec"
source_dir="$app/source"
previous=$(readlink -f "$app/project")
mode=$(cat "$app/deploy-mode")
case "$mode" in trade|observe) ;; *) exit 2 ;; esac

# Respect an operator who stopped the bot.
systemctl --user is-active --quiet poopec.service || exit 0
branch=master
if [ -f "$app/deploy-branch" ]; then branch=$(cat "$app/deploy-branch"); fi
case "$branch" in master|dev) ;; *) exit 2 ;; esac
git -C "$source_dir" fetch --no-tags origin "refs/heads/$branch"
revision=$(git -C "$source_dir" rev-parse 'FETCH_HEAD^{commit}')
current=$(git -C "$previous" rev-parse HEAD)
[ "$revision" != "$current" ] || exit 0
git -C "$source_dir" merge-base --is-ancestor "$current" "$revision"
mkdir -p "$app/releases"
release=$(mktemp -d "$app/releases/$revision.XXXXXX")
git -C "$source_dir" worktree add --detach "$release" "$revision"
remove_candidate() {
    git -C "$source_dir" worktree remove --force "$release"
}
# Keep the existing process and its virtualenv intact while testing the new tree.
if command -v uv >/dev/null 2>&1; then uv_bin=$(command -v uv); else uv_bin="$HOME/.local/bin/uv"; fi
if ! (cd "$release" && "$uv_bin" sync --locked && "$uv_bin" run --locked python -m unittest discover -s tests); then
    remove_candidate
    exit 1
fi
if ! sh "$release/install.sh" "$mode" || ! systemctl --user is-active --quiet poopec.service; then
    sh "$previous/install.sh" "$mode"
    remove_candidate
    exit 1
fi
echo "Deployed $revision ($mode)"
# The original checkout owns the linked worktrees and is never removed.
# Keep the previous release as well as the active release.
for old in "$app/releases/"*; do
    [ "$old" = "$release" ] || [ "$old" = "$previous" ] || git -C "$source_dir" worktree remove --force "$old"
done
