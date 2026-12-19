#!/usr/bin/env bash
set -euo pipefail

request=${1:?Missing pull request}
case "${JOB_NAME:?}:$request" in
    'agromega-registry-tunnel-smoke:registry-smoke-pull '*|'agromega-core-production:registry-core-pull '*) ;;
    *) echo "Unknown registry pull request" >&2; exit 1 ;;
esac
ssh_options=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10
    -o ServerAliveInterval=15 -o ServerAliveCountMax=4)
admin=bugaga@159.65.31.95
release_ssh=deploy/jenkins/production/ssh-release.sh

client_ip=$(ssh "${ssh_options[@]}" -n "$admin" 'printf "%s\n" "${SSH_CONNECTION%% *}"')
[[ $client_ip =~ ^[0-9A-Fa-f:.]+$ ]]
bash "$release_ssh" "registry-preflight $client_ip"

dir=$(mktemp -d /tmp/agro-registry-ssh.XXXXXX)
socket="$dir/control"
close_tunnel() {
    if [[ -S $socket ]]; then
        ssh "${ssh_options[@]}" -S "$socket" -O exit "$admin" >/dev/null
    fi
    rmdir "$dir"
}
trap close_tunnel EXIT
ssh "${ssh_options[@]}" -M -S "$socket" -fNT -o ExitOnForwardFailure=yes \
    -R 127.0.0.1:15000:127.0.0.1:15000 "$admin"
bash "$release_ssh" "$request"
close_tunnel
trap - EXIT
ssh "${ssh_options[@]}" -n "$admin" '
    set -e
    listeners=$(/usr/sbin/ss -ltn "sport = :15000" | awk "NR > 1")
    test -z "$listeners"
    echo "Registry tunnel closed on Droplet"
'
