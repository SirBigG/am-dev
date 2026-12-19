#!/usr/bin/env bash
set -euo pipefail
umask 077

[[ $EUID == 0 ]]
nginx=bugaga-nginx-1
public=https://agromega.in.ua
source_file=/home/bugaga/am-dev/nginx/nginx_prod.conf
work=$(mktemp -d /var/tmp/agromega-registry-nginx.XXXXXX)

exec 9>>/run/lock/agromega-nginx-reload.lock
flock -w 60 9

probe() {
    curl --noproxy '*' --resolve agromega.in.ua:443:127.0.0.1 \
        --silent --show-error --max-time 10 -D - -o /dev/null "$public$1" |
        tr -d '\r'
}
release_header() {
    probe /service-worker.js |
        awk 'NR==1 {if ($2 != 200) exit 1} tolower($1)=="x-agro-core-release:" {print $2}'
}
baseline=$(release_header)
[[ $baseline == baseline || $baseline =~ ^[0-9a-f]{40}-[0-9]+$ ]]

docker cp "$nginx:/etc/nginx/nginx.conf" "$work/previous.conf"
cmp "$source_file" "$work/previous.conf"
awk '
    /^[[:space:]]*location[[:space:]]+@proxy_to_app[[:space:]]*\{/ {
        print "        include /src/registry/location.conf;"
        matches++
    }
    {print}
    END {if (matches != 1) exit 1}
' "$work/previous.conf" > "$work/candidate.conf"
test "$(grep -Fc 'include /src/registry/location.conf;' "$work/candidate.conf")" -eq 1

docker cp "$work/candidate.conf" "$nginx:/etc/nginx/nginx.registry-candidate.conf"
docker exec "$nginx" nginx -t -c /etc/nginx/nginx.registry-candidate.conf

verify() {
    local response attempt
    for attempt in {1..8}; do
        if response=$(probe /v2/) &&
           [[ $(awk 'NR==1 {print $2}' <<< "$response") == 401 ]] &&
           grep -Fxi 'Docker-Distribution-Api-Version: registry/2.0' <<< "$response" &&
           grep -qi '^WWW-Authenticate: Basic ' <<< "$response" &&
           [[ $(release_header) == "$baseline" ]]; then
            return 0
        fi
        sleep 1
    done
    return 1
}

if docker cp "$work/candidate.conf" "$nginx:/etc/nginx/nginx.conf" &&
   docker exec "$nginx" nginx -t &&
   docker exec "$nginx" nginx -s reload &&
   verify &&
   cp "$work/candidate.conf" "$source_file"; then
    printf 'Registry authentication verified. Web release: %s. Backup: %s\n' "$baseline" "$work/previous.conf"
else
    echo "Registry verification failed; restoring Nginx." >&2
    docker cp "$work/previous.conf" "$nginx:/etc/nginx/nginx.conf"
    docker exec "$nginx" nginx -t
    docker exec "$nginx" nginx -s reload
    cp "$work/previous.conf" "$source_file"
    exit 1
fi
