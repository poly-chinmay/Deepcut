#!/bin/sh
# From your own computer: puts the committed version of this folder on the rented server in trial/settings, and starts it there.
# The first time takes about 10 minutes, later ones about 3. If a new version doesn't start, the old one goes on.
set -eu
cd "$(dirname "$0")/.."
settings=${SETTINGS:-trial/settings}
[ -r "$settings" ] || { echo "First copy trial/settings.example to trial/settings and fill it in." >&2; exit 2; }
get() { sed -n "s/^$1=//p" "$settings" | tail -1; }
SERVER=$(get SERVER) DOMAIN=$(get DOMAIN) VIDEOS_FROM=$(get VIDEOS_FROM)
echo "$DOMAIN" | grep -Eqx '[a-z0-9-]+(\.[a-z0-9-]+)+' || { echo "DOMAIN must be a name such as deepcut.example." >&2; exit 2; }
case "$SERVER" in -*|*[!A-Za-z0-9@.:_-]*|'') echo "SERVER must look like root@203.0.113.7." >&2; exit 2;; esac
python3 -c "import sys; from hosted import legal; legal.check('https://' + sys.argv[1])" "$DOMAIN"        # before anything else: unfinished legal pages
fingerprint=
if [ -n "$VIDEOS_FROM" ]; then fingerprint=$(python3 "$VIDEOS_FROM/server/send.py" "https://$DOMAIN" | sed -n 's/.*LIBRARY_FINGERPRINT=//p'); [ -n "$fingerprint" ] || { echo "There is no Deepcut in $VIDEOS_FROM." >&2; exit 2; }; fi
release=$(git rev-parse --short=12 HEAD)
# Some companies, such as Azure, give no root but a user who may become it with sudo.
case "$SERVER" in root@*) as="sh -c";; *) as="sudo sh -c";; esac
# shellcheck disable=SC2086  # several options
on() { ssh -o StrictHostKeyChecking=accept-new ${SSH_OPTIONS:-} "$SERVER" "$as '$(printf '%s' "$1" | sed "s/'/'\\\\''/g")'"; }

echo "== Send $release to $SERVER"
# The server keeps its own state/, backups/ and .env. Everything else there becomes what is in git.
git archive --format=tar HEAD | on 'set -eu; umask 022; rm -rf /opt/deepcut.new; mkdir -p /opt/deepcut /opt/deepcut.new; tar -xf - -C /opt/deepcut.new
    command -v rsync > /dev/null || { apt-get update -qq; apt-get install -y -qq rsync > /dev/null; }
    rsync -a --inplace --delete --exclude=/.env --exclude=/state --exclude=/backups /opt/deepcut.new/ /opt/deepcut/; rm -rf /opt/deepcut.new'
{ echo "COMPOSE_FILE=compose.yaml:trial/compose.yaml"; grep -E '^(DOMAIN|SMTP_URL|SIGN_UP|EARLY_A_DAY|CODES_AN_HOUR|CODES_A_DAY|ACME_SERVER)=' "$settings"; echo "MAIL_FROM='$(get MAIL_FROM)'"; echo "LIBRARY_FINGERPRINT=$fingerprint"; } |
    on 'set -eu; cd /opt/deepcut; umask 077; cat > .env.new; [ ! -e .env ] || grep -E "^(RELEASE|PREVIOUS)=" .env >> .env.new || true; mv .env.new .env'
on "/opt/deepcut/trial/server.sh $release"
echo "== https://$DOMAIN"
