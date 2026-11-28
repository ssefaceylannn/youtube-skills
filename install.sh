#!/usr/bin/env bash
# Copies the yt-* skills into ~/.claude/skills so they work from any folder.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$HOME/.claude/skills"
cp -r "$HERE"/.claude/skills/yt-* "$HOME/.claude/skills/"
if [ -f "$HERE/profil/voice.md" ]; then
  mkdir -p "$HOME/.claude/youtube" && cp "$HERE/profil/voice.md" "$HOME/.claude/youtube/voice.md"
fi
echo "installed: $(ls -d "$HERE"/.claude/skills/yt-* | xargs -n1 basename | tr '\n' ' ')"
