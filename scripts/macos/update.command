#!/bin/bash
# Update this folder to the latest version on GitHub, then restart the service.
# Your data (wm_data/), keys.txt and config.env are not touched.
cd "$(dirname "$0")/../.." || exit 1
if ! git rev-parse --git-dir >/dev/null 2>&1; then
  echo "這個文件夾不是用 git 取得的，無法自動更新。請重新下載新版本，把 wm_data、keys.txt、config.env 複製過去。"; exit 1
fi
CHANGED="$(git status --porcelain --untracked-files=no)"
if [ -n "$CHANGED" ]; then
  echo "下面這些文件在本機被改過，先不更新（避免覆蓋你的改動）："; echo "$CHANGED"; exit 1
fi
echo "== 當前版本：$(git describe --tags --always 2>/dev/null)，從 GitHub 拉取更新"
git pull --ff-only || { echo "更新失敗，沒有改動任何文件。"; exit 1; }
echo "== 已更新到：$(git log -1 --format='%h %s')"
exec "$(pwd)/scripts/macos/install-and-start.command"
