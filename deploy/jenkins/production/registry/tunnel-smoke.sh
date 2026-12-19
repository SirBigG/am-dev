#!/usr/bin/env bash
set -euo pipefail

ssh_options=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10
    -o ServerAliveInterval=15 -o ServerAliveCountMax=4)
admin=bugaga@159.65.31.95
release_ssh=deploy/jenkins/production/ssh-release.sh
repository=127.0.0.1:15000/agromega/registry-smoke

case "${1:?}" in
    publish)
        curl -fsS --max-time 5 http://127.0.0.1:15000/v2/ >/dev/null
        probe="$repository:jenkins-${BUILD_NUMBER:?}"
        dir=$(mktemp -d /tmp/agro-registry-build.XXXXXX)
        trap 'rm -rf -- "$dir"' EXIT
        printf 'Jenkins registry smoke %s\n' "$BUILD_NUMBER" > "$dir/probe.txt"
        printf 'FROM scratch\nCOPY probe.txt /probe.txt\n' > "$dir/Dockerfile"
        docker buildx build --platform linux/amd64 --provenance=false --load -t "$probe" "$dir" >&2
        docker push "$probe" >&2
        docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' "$probe" |
            awk -v repo="$repository" 'index($0,repo "@")==1 {sub(/^[^@]+@/,""); print}'
        ;;
    pull)
        [[ ${PROBE_DIGEST:?} =~ ^sha256:[0-9a-f]{64}$ ]]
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
        bash "$release_ssh" "registry-smoke-pull $PROBE_DIGEST"
        ;;
    *) exit 2 ;;
esac
