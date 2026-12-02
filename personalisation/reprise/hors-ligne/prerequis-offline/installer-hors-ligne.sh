#!/bin/sh
set -eu
if [ "$(id -u)" != 0 ]; then
  echo 'Lancer avec sudo sur la machine de remplacement.' >&2
  exit 1
fi
. /etc/os-release
if [ "$ID" != ubuntu ] || [ "$VERSION_ID" != 26.04 ] || [ "$(dpkg --print-architecture)" != amd64 ]; then
  echo 'Lot réservé à Ubuntu 26.04 amd64.' >&2
  exit 1
fi
if command -v docker >/dev/null 2>&1 && docker ps -a --format '{{.Names}}' 2>/dev/null | sed -n '/^nomad_/p' | read -r existing; then
  echo 'Des conteneurs Nomad existent déjà. Ne pas appliquer ce lot à la machine active.' >&2
  exit 1
fi
KIT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
(cd "$KIT_DIR" && sha256sum -c SHA256SUMS)
export DEBIAN_FRONTEND=noninteractive
mkdir -p /var/cache/apt/archives /run/nomad-offline-apt/sources.list.d
: > /run/nomad-offline-apt/sources.list
set --
for paquet in "$KIT_DIR"/debs/*.deb; do
  destination="/var/cache/apt/archives/$(basename "$paquet")"
  cp "$paquet" "$destination"
  set -- "$@" "$destination"
done
apt-get --no-download --no-remove -o Dir::Etc::sourcelist=/run/nomad-offline-apt/sources.list -o Dir::Etc::sourceparts=/run/nomad-offline-apt/sources.list.d -o Dpkg::Options::=--force-confold --no-install-recommends -y install "$@"
systemctl enable --now docker
python3 --version
docker version
docker compose version
