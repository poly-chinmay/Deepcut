#!/bin/sh
# Installs Blood into ~/.blood, but only the very files that were used when this was written: their fingerprints are in blood.sha256.
# It unpacks the release itself, in the places where Blood's own installer puts it, because that installer changes on the website without notice.
# For a newer Blood change VERSION and the fingerprints together, and look at what changed.
set -eu
VERSION=0.0.30
here=$(cd "$(dirname "$0")" && pwd)
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) kind=linux-x86_64;; Linux-aarch64) kind=linux-arm64;; Darwin-arm64) kind=macos-arm64;;
    *) echo "There is no Blood for this kind of computer." >&2; exit 2;;
esac
archive=$(grep -oE "blood-$VERSION-[a-z0-9_-]*\.tar\.gz" "$here/blood.sha256" | grep -F -- "$kind") || { echo "No fingerprint for $kind in blood.sha256." >&2; exit 2; }
temp=$(mktemp -d); trap 'rm -rf "$temp"' EXIT
curl -fsSL "https://github.com/anomalyco/blood/releases/download/v$VERSION/$archive" -o "$temp/$archive"
wanted=$(grep -F -- "  $archive" "$here/blood.sha256" | cut -d' ' -f1)
found=$( (sha256sum "$temp/$archive" 2>/dev/null || shasum -a 256 "$temp/$archive") | cut -d' ' -f1)
[ "$found" = "$wanted" ] || { echo "Blood $VERSION is not the one that was checked ($found)." >&2; exit 1; }
home=$HOME/.blood place=$HOME/.blood/toolchains/v$VERSION
rm -rf "$place.new"; mkdir -p "$place.new" "$home/bin"
tar -xzpf "$temp/$archive" -C "$place.new"
"$place.new/blood" --version
rm -rf "$place"; mv "$place.new" "$place"
ln -sfn "toolchains/v$VERSION" "$home/default"
ln -sf ../default/blood "$home/bin/blood"
ln -sf ../default/blood-dev "$home/bin/blood-dev"
