#!/usr/bin/env bash
# gpubnb-space <space>          opens VS Code on /workspace with the examples of the space
# gpubnb-space <space> --check  runs the space's example once, as proof that its tools work
set -Eeuo pipefail
space="${1:?space}"
source="/opt/gpubnb/examples/$space"
[[ "$space" =~ ^[a-z-]+$ && -d "$source" ]] || { echo "unknown_space:$space" >&2; exit 2; }
if [[ "${2:-}" == "--check" ]]; then
  cp -r "$source/." /workspace/
  cd /workspace
  python3 essai.py
  echo "gpubnb_space_ok:$space"
  exit 0
fi
cp -rn "$source/." /workspace/
rm -f /workspace/WELCOME.md
# The renter lands on the French instructions and sees the example run by itself.
# The AI chat panel of the editor has no service behind it here.
mkdir -p /workspace/.vscode "$HOME/.local/share/code-server/User"
cat > "$HOME/.local/share/code-server/User/settings.json" <<'JSON'
{
  "chat.disableAIFeatures": true,
  "files.exclude": { "**/.vscode": true },
  "security.workspace.trust.enabled": false,
  "task.allowAutomaticTasks": "on",
  "workbench.secondarySideBar.defaultVisibility": "hidden",
  "workbench.startupEditor": "readme"
}
JSON
cat > /workspace/.vscode/tasks.json <<'JSON'
{ "version": "2.0.0", "tasks": [{ "label": "essai", "type": "shell", "command": "python3 essai.py; exec bash",
  "problemMatcher": [], "presentation": { "reveal": "always", "focus": true }, "runOptions": { "runOn": "folderOpen" } }] }
JSON
exec code-server --bind-addr 0.0.0.0:3000 --auth none --disable-telemetry --disable-update-check /workspace
