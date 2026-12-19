#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

# Reuse the dedicated local Engine and create a separate route and network.
compose=(docker compose -f ../local/compose.yaml)
state=../local/.state
staging="$state/production-config"
umask 077
mkdir -p "$staging/route" "$staging/state"
cp release-server.sh "$staging/release-server.sh"
cp staging-nginx.conf "$staging/nginx.conf"
if [[ ! -f $state/prod-config-client ]]; then
    ssh-keygen -q -t ed25519 -N '' -f "$state/prod-config-client"
fi
{
    printf '%s\n' 'Host agro-production-config-staging' '    HostName 127.0.0.1' \
        '    Port 22272' '    User root' "    IdentityFile \"$(cd "$state" && pwd)/prod-config-client\"" \
        "    UserKnownHostsFile \"$(cd "$state" && pwd)/known_hosts\"" \
        '    GlobalKnownHostsFile /dev/null' '    IdentitiesOnly yes' '    ProxyCommand none'
} > "$state/production-config-ssh"
printf 'restrict,command="bash /staging/production-config/release-server.sh staging" %s\n' \
    "$(cat "$state/prod-config-client.pub")" > "$staging/authorized-key"
"${compose[@]}" exec -T staging bash -se <<'REMOTE'
[[ $(hostname) == agro-jenkins-staging ]]
route=/staging/production-config/route/core.conf
if [[ ! -f $route ]]; then
    baseline=$(sed -nE 's/^set \$core_upstream http:\/\/([A-Za-z0-9_.-]+):8081;$/\1/p' /staging/route/core.conf)
    [[ $baseline == agromega-core-staging-* && $baseline =~ ^[A-Za-z0-9_.-]+$ ]]
    docker inspect -f '{{.State.Running}}' "$baseline" | grep -Fx true >/dev/null
    printf 'set $core_release baseline;\nset $core_upstream http://%s:8081;\n' "$baseline" > "$route"
    printf '%s\n' "$baseline" > /staging/production-config/baseline-container
fi
baseline=$(cat /staging/production-config/baseline-container)
network=agro-production-config-staging
docker network inspect "$network" >/dev/null 2>&1 || docker network create "$network"
if [[ -z $(docker inspect -f "{{with index .NetworkSettings.Networks \"$network\"}}{{.NetworkID}}{{end}}" "$baseline") ]]; then
    docker network connect "$network" "$baseline"
fi
nginx=agro-production-config-staging-nginx
if ! docker container inspect "$nginx" >/dev/null 2>&1; then
    docker run -d --name "$nginx" --network "$network" -p 127.0.0.1:18082:8080 \
        -v /staging/production-config/nginx.conf:/etc/nginx/conf.d/default.conf:ro \
        -v /staging/production-config/route:/etc/agro-production-config-route:ro nginx:alpine
fi
if ! grep -Fxq "$(cat /staging/production-config/authorized-key)" /root/.ssh/authorized_keys; then
    cat /staging/production-config/authorized-key >> /root/.ssh/authorized_keys
fi
curl -fsS --retry 3 -D - -o /dev/null http://127.0.0.1:18082/service-worker.js
REMOTE
