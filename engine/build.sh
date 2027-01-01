#!/bin/sh
# Builds the engine: engine/deepcut-engine for this computer and app/engine.wasm for the web page.
#   engine/build.sh            both
#   engine/build.sh native     only the program
#   engine/build.sh wasm       only the web version
set -eu
version=0.0.30
cd "$(dirname "$0")"
PATH="$HOME/.blood/bin:$HOME/.local/blood:$PATH"

command -v blood >/dev/null || { echo "Blood is not installed. Deepcut needs version $version: https://github.com/anomalyco/blood/releases" >&2; exit 1; }
found=$(blood --version)
case " $found " in
  *[\ v]$version\ *) ;;
  *) echo "This needs Blood $version, but found: $found" >&2; echo "Get it with: blood toolchain install $version" >&2; exit 1 ;;
esac

what=${1:-all}
case $what in all|native|wasm) ;; *) echo "usage: engine/build.sh [native|wasm]" >&2; exit 2 ;; esac
[ "$what" = wasm ] || blood build engine.main -o deepcut-engine
[ "$what" = native ] || blood build engine --target wasm32-unknown-unknown --emit cdylib -o ../app/engine.wasm
[ "$what" = native ] || chmod 644 ../app/engine.wasm
