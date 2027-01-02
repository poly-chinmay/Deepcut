#!/bin/sh
# On the rented server, as root: makes a fresh Ubuntu 24.04 ready and starts this release, or changes to it. trial/send.sh runs it, and it
# can run again at any time.   trial/server.sh <release>
set -eu
release=$1
cd /opt/deepcut
say() { echo "== $*"; }
# shellcheck disable=SC1091
. /etc/os-release
[ "$ID $VERSION_ID" = "ubuntu 24.04" ] || { echo "This is made for Ubuntu 24.04, and here is $PRETTY_NAME." >&2; exit 2; }

say "Programs"
export DEBIAN_FRONTEND=noninteractive
if ! command -v docker > /dev/null || ! docker compose version > /dev/null 2>&1 || ! docker buildx version > /dev/null 2>&1 || ! command -v ufw > /dev/null; then
    apt-get update -qq
    apt-get install -y -qq docker.io docker-compose-v2 docker-buildx ufw unattended-upgrades > /dev/null
fi

say "Doors: only ssh with a key, and the web"
install -m 644 trial/system/sshd.conf /etc/ssh/sshd_config.d/10-deepcut.conf
sshd -t                                              # a line of its own: with && a mistake would leave passwords on, and nobody would notice
systemctl reload ssh
ufw allow 22/tcp > /dev/null; ufw allow 80/tcp > /dev/null; ufw allow 443/tcp > /dev/null; ufw --force enable > /dev/null

say "Updates, logs, backups and watching"
install -m 644 trial/system/upgrades.conf /etc/apt/apt.conf.d/60deepcut
mkdir -p /etc/systemd/journald.conf.d
install -m 644 trial/system/journald.conf /etc/systemd/journald.conf.d/deepcut.conf
systemctl restart systemd-journald
if ! cmp -s trial/system/docker.json /etc/docker/daemon.json; then install -D -m 644 trial/system/docker.json /etc/docker/daemon.json; systemctl restart docker; fi
if [ ! -e /swapfile ] && [ "$(awk '/MemTotal/ { print $2 }' /proc/meminfo)" -lt 6000000 ] && [ -z "${NO_SWAP:-}" ]; then     # for building
    fallocate -l 2G /swapfile; chmod 600 /swapfile; mkswap /swapfile > /dev/null; swapon /swapfile; echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
install -m 755 trial/deepcut /usr/local/bin/deepcut
mkdir -p state/watch backups; chmod 711 state; chmod 755 state/watch; chmod 700 backups
[ -e state/mail-password ] || install -m 400 -o 10001 /dev/null state/mail-password

say "Build $release"
# shellcheck disable=SC2086  # several options
docker image inspect "deepcut:$release" > /dev/null 2>&1 || docker build -q ${BUILD_OPTIONS:-} -t "deepcut:$release" -f hosted/Dockerfile .

say "Start"
parts="edge certificate"; [ ! -s state/mail-password ] || parts="$parts worker"
if [ -z "$(docker compose ps -q api)" ] || [ ! -s state/mail-password ]; then         # nobody uses it yet
    { grep -v '^RELEASE=' .env; echo "RELEASE=$release"; } > .env.new; chmod 600 .env.new; mv .env.new .env
else
    ops/backup.sh
    ops/deploy.sh "$release"
    docker compose up -d --no-deps --no-build --wait edge certificate
    docker compose exec -T edge sh /etc/trial/edge.sh again          # its settings are files and not in the image
    docker compose restart certificate
fi
# shellcheck disable=SC2086  # several parts
docker compose up -d --no-build --wait --wait-timeout 300 $parts
for unit in trial/system/*.service trial/system/*.timer; do install -m 644 "$unit" /etc/systemd/system/; done
systemctl daemon-reload
systemctl enable -q --now deepcut-backup.timer deepcut-watch.timer
# Room for the next releases: all but the two that run or can come back.
keep=$(sed -nE 's/^(RELEASE|PREVIOUS)=/deepcut:/p' .env)
for image in $(docker image ls --format '{{.Repository}}:{{.Tag}}' deepcut | grep -vxF "$keep" || true); do docker image rm "$image" > /dev/null || true; done
docker builder prune -f --filter until=240h > /dev/null
say "Done"
deepcut status
