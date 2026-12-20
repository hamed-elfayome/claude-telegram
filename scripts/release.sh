#!/bin/bash
# Release: build the source tarball (src + license) as a release asset, tag, publish, then point the formula in
# hamed-elfayome/homebrew-tap at it (so users install with: brew install hamed-elfayome/tap/claude-telegram).
#   scripts/release.sh 1.0.0            (append -beta.N for a pre-release)
set -euo pipefail
V="${1:?usage: scripts/release.sh <version>}"
cd "$(dirname "$0")/.."
REPO="hamed-elfayome/claude-telegram"
TAP="hamed-elfayome/homebrew-tap"
NAME="claude-telegram-$V"
WORK="$(mktemp -d)"
OUT="$WORK/$NAME.tar.gz"

sed -i '' "s/^VERSION = '.*'/VERSION = '$V'/" src/ctg.py
git commit -qam "Release v$V" || true
tar --exclude '__pycache__' -s "|^|$NAME/|" -czf "$OUT" src LICENSE NOTICE
SHA=$(shasum -a 256 "$OUT" | cut -d' ' -f1)
git tag "v$V" && git push origin HEAD "v$V"
PRE=""; [[ "$V" == *-* ]] && PRE="--prerelease"
gh release create "v$V" "$OUT" $PRE --title "v$V" --generate-notes

gh repo clone "$TAP" "$WORK/tap" -- -q
F="$WORK/tap/Formula/claude-telegram.rb"
sed -i '' -e "s|^  url \".*\"|  url \"https://github.com/$REPO/releases/download/v$V/$NAME.tar.gz\"|" \
          -e "s/^  sha256 \".*\"/  sha256 \"$SHA\"/" "$F"
git -C "$WORK/tap" commit -qam "claude-telegram $V" && git -C "$WORK/tap" push -q
echo "Released v$V ($SHA): brew install hamed-elfayome/tap/claude-telegram"
