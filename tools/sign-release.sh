#!/usr/bin/env bash
# Sign a backupmanager release with your SSH key, so copies that trust that key only update to versions you signed.
#   tools/sign-release.sh [path/to/private/key]      (default: ~/.ssh/id_ed25519)
# Writes SHA256SUMS (checksums of the script and its plugins) and SHA256SUMS.sig (an `ssh-keygen -Y sign`
# signature). Run it after your last change and commit both files with the release.
set -euo pipefail
cd "$(dirname "$0")/.."
KEY="${1:-$HOME/.ssh/id_ed25519}"
[[ -r "$KEY" ]] || { echo "No private key at $KEY — pass the path as the first argument." >&2; exit 1; }
sha256sum backupmanager.py modules/*.py modules/index.json > SHA256SUMS   # (index.json: the add-on list the app checks)
rm -f SHA256SUMS.sig
ssh-keygen -Y sign -f "$KEY" -n backupmanager-release SHA256SUMS
echo
echo "✅ Signed $(grep -c . SHA256SUMS) files. Commit SHA256SUMS and SHA256SUMS.sig with this release:"
echo "     git add SHA256SUMS SHA256SUMS.sig && git commit -m 'Sign release' && git push"
if [[ -r "$KEY.pub" ]]; then
  echo "In backupmanager on each computer: Logs & System › Check for Updates › 🔏 Signed Updates… and trust:"
  echo "     $(cat "$KEY.pub")"
fi
