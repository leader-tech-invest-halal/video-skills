#!/usr/bin/env bash
# Installe les skills dans Claude Code (dossier ~/.claude/skills). À lancer depuis le dossier video-skills.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p ~/.claude/skills
for s in skills/*/; do
  name=$(basename "$s")
  rm -rf ~/.claude/skills/"$name"
  cp -r "$s" ~/.claude/skills/"$name"
  echo "installé : $name"
done
echo "Terminé. Redémarre Claude Code pour que les skills soient détectés."
