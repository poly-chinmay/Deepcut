#!/bin/sh
# Installs Blood, but only the very files that were used when this was written: the installer's fingerprint is here, the archives' are in blood.sha256.
# For a newer Blood change VERSION and both fingerprints together, and look at what changed.
set -eu
VERSION=0.0.30 INSTALLER=aa370ee4ec5204e7c76273840e27af55ca55a72f8171f29de323aae0ad6a2a6e
here=$(cd "$(dirname "$0")" && pwd)
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) kind=linux-x86_64;; Linux-aarch64) kind=linux-arm64;; Darwin-arm64) kind=macos-arm64;;
    *) echo "There is no Blood for this kind of computer." >&2; exit 2;;
esac
archive=$(grep -oE "blood-$VERSION-[a-z0-9_-]*\.tar\.gz" "$here/blood.sha256" | grep -F -- "$kind") || { echo "No fingerprint for $kind in blood.sha256." >&2; exit 2; }
temp=$(mktemp -d); trap 'rm -rf "$temp"' EXIT
curl -fsSL https://blood-lang.org/install.sh -o "$temp/install.sh"
found=$( (sha256sum "$temp/install.sh" 2>/dev/null || shasum -a 256 "$temp/install.sh") | cut -d' ' -f1)
[ "$found" = "$INSTALLER" ] || { echo "Blood's installer is not the one that was checked ($found)." >&2; exit 1; }
curl -fsSL "https://github.com/anomalyco/blood/releases/download/v$VERSION/$archive" -o "$temp/$archive"
sh "$temp/install.sh" --version "$VERSION" --archive "$temp/$archive" --checksums "$here/blood.sha256"
