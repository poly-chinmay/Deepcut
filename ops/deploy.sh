#!/bin/sh
# Brings out a release without closing Deepcut:  ops/deploy.sh <release>      an image deepcut:<release>, see docs/operations.md
# Goes back to the one before:                   ops/deploy.sh --back
# New copies of the api start beside the old ones. Only when all of them answer do the old ones stop. Otherwise the new ones go, and nothing has changed.
set -eu
cd "$(dirname "$0")/.."
env=${DEEPCUT_ENV:-.env}
touch "$env"
compose() { docker compose --env-file "$env" "$@"; }
kept() { sed -n "s/^$1=//p" "$env" | tail -1; }
now=$(kept RELEASE); now=${now:-latest}
case ${1:-} in
    --back) release=$(kept PREVIOUS); [ -n "$release" ] || { echo "There is no release to go back to." >&2; exit 2; };;
    ''|-*) echo "Use: ops/deploy.sh <release> | --back" >&2; exit 2;;
    *) release=$1;;
esac
docker image inspect "deepcut:$release" > /dev/null || { echo "There is no image deepcut:$release here." >&2; exit 2; }
export RELEASE="$release"                                # goes before what $env says

old=$(compose ps -q api)
copies=$(echo "$old" | grep -c . || true); [ "$copies" -gt 0 ] || copies=2
# shellcheck disable=SC2086  # several ids
drop() { [ -z "$1" ] || { docker stop -t 30 $1 > /dev/null; docker rm $1 > /dev/null; }; }
# The database only ever gains things in a release, so the release before works with it too, and going back leaves it alone.
[ "${1:-}" = --back ] || compose run --rm -T migrate
fine=1; compose up -d --no-deps --no-recreate --no-build --scale api=$((copies + $(echo "$old" | grep -c . || true))) --wait --wait-timeout "${DEPLOY_WAIT:-90}" api || fine=
new=$(compose ps -qa api | grep -vxF "${old:-none}" || true)
if [ -z "$fine" ] || [ -z "$new" ]; then
    for id in $new; do docker logs --tail 5 "$id" >&2 || true; done
    drop "$new"
    echo "$release did not start. $now goes on as before." >&2
    exit 1
fi
# The edge needs a few seconds to see that a copy is gone, and tries two others meanwhile. So never two at once.
for id in $old; do sleep 7; drop "$id"; done
if ! compose up -d --no-deps --no-build --wait --wait-timeout "${DEPLOY_WAIT:-90}" worker; then echo "The worker of $release does not start, so mail waits. Go back with: ops/deploy.sh --back" >&2; fine=; fi
{ grep -Ev '^(RELEASE|PREVIOUS)=' "$env" || true; echo "RELEASE=$release"; [ "$release" = "$now" ] && echo "PREVIOUS=$(kept PREVIOUS)" || echo "PREVIOUS=$now"; } > "$env.new"
mv "$env.new" "$env"
echo "Deepcut runs $release. Back to $now: ops/deploy.sh --back"
[ -n "$fine" ]
