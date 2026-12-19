#!/usr/bin/env bash
set -euo pipefail

action=${1:?}
release=${2:?}
[[ $release =~ ^[0-9a-f]{12}-[0-9]+$ ]]
config=/etc/agromega/staging-core.conf
[[ -r $config ]] || { echo "Missing staging configuration: $config" >&2; exit 1; }
source "$config"
[[ ${ENVIRONMENT:-} == staging ]]
[[ $(hostname) == "${EXPECTED_HOSTNAME:?}" ]]
[[ $(uname -m) == x86_64 ]]
: "${NGINX_CONTAINER:?}" "${NETWORK:?}" "${UPSTREAM_FILE:?}" "${CORE_ENV_FILE:?}"
: "${HEALTH_HOST:?}" "${HEALTH_PATH:?}" "${PUBLIC_HEALTH_URL:?}"
[[ -f $UPSTREAM_FILE && -r $CORE_ENV_FILE ]]
docker network inspect "$NETWORK" >/dev/null
docker exec "$NGINX_CONTAINER" nginx -t

name="agromega-core-staging-$release"
image="agromega-core-staging:$release"

health() {
    docker exec "$name" python -c '
import http.client
import sys

connection = http.client.HTTPConnection("127.0.0.1", 8081, timeout=5)
connection.request("GET", sys.argv[2], headers={
    "Host": sys.argv[1], "X-Forwarded-Proto": "https"
})
status = connection.getresponse().status
print(f"Candidate health HTTP {status}")
sys.exit(not 200 <= status < 300)
' "$HEALTH_HOST" "$HEALTH_PATH"
}

case "$action" in
    preflight) ;;
    start)
        docker image inspect "$image" >/dev/null
        docker run -d --pull=never --name "$name" --network "$NETWORK" \
            --env-file "$CORE_ENV_FILE" "${CORE_RUN_ARGS[@]}" "$image" \
            daphne -b 0.0.0.0 -p 8081 settings.asgi:application
        ;;
    health)
        for ((attempt=1; attempt<=30; attempt++)); do
            if health; then exit 0; fi
            sleep 2
        done
        exit 1
        ;;
    switch)
        (
            flock -n 9
            health
            previous=$(cat "$UPSTREAM_FILE")
            next=$(mktemp "${UPSTREAM_FILE}.XXXXXX")
            trap 'rm -f -- "$next"' EXIT
            write_upstream() {
                printf '%s\n' "$1" > "$next"
                chmod --reference="$UPSTREAM_FILE" "$next"
                mv -f -- "$next" "$UPSTREAM_FILE"
            }
            write_upstream "set \$core_upstream http://$name:8081;"
            if docker exec "$NGINX_CONTAINER" nginx -t &&
               docker exec "$NGINX_CONTAINER" nginx -s reload &&
               [[ $(curl -fsS --max-time 10 --retry 2 -o /dev/null -w '%{http_code}' "$PUBLIC_HEALTH_URL") =~ ^2[0-9][0-9]$ ]]; then
                echo "Staging Nginx switched to $name"
            else
                echo "Switch verification failed, restoring previous upstream" >&2
                write_upstream "$previous"
                docker exec "$NGINX_CONTAINER" nginx -t
                docker exec "$NGINX_CONTAINER" nginx -s reload
                exit 1
            fi
        ) 9>"${UPSTREAM_FILE}.lock"
        ;;
    *) exit 2 ;;
esac
