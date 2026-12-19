#!/usr/bin/env bash
set -euo pipefail
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin

die() { echo "$*" >&2; exit 1; }

# A dedicated SSH key invokes this installed script as a forced command.
read -r -a request <<< "${SSH_ORIGINAL_COMMAND:-}"
action=${request[0]:-}
release=${request[1]:-}
expected_image=${request[2]:-}
allow_migrate=${request[3]:-}
allow_static=${request[4]:-}
case "$action" in
    upload|deploy)
        [[ $release =~ ^[0-9a-f]{40}-[0-9]+$ &&
           $expected_image =~ ^sha256:[0-9a-f]{64}$ ]] || die "Invalid release or image ID"
        if [[ $action == deploy ]]; then
            [[ ${#request[@]} == 5 && $allow_migrate =~ ^(true|false)$ &&
               $allow_static =~ ^(true|false)$ ]] || die "Invalid deploy options"
        else
            [[ ${#request[@]} == 3 ]] || die "Invalid upload request"
        fi
        ;;
    rollback) [[ ${#request[@]} == 1 ]] || die "Invalid rollback request" ;;
    *) die "Expected upload, deploy or rollback" ;;
esac

source /etc/agromega/core-release.conf
[[ $(hostname) == "${EXPECTED_HOSTNAME:?}" ]] || die "Unexpected deployment host"
[[ $PUBLIC_URL == https://agromega.in.ua && $STATIC_CDN == https://agromega.ams3.cdn.digitaloceanspaces.com ]] ||
    die "Unexpected production endpoint"
[[ -r $CORE_ENV_FILE && -d $STATE_DIR && -f $UPSTREAM_FILE ]] ||
    die "Production release prerequisites are missing"
docker network inspect "$NETWORK" >/dev/null
docker exec "$NGINX_CONTAINER" nginx -t

exec 8>"$STATE_DIR/release.lock"
flock -n 8 || die "Another release operation is active"

image="agromega-core-release:$release"
verify_image() {
    [[ $(docker image inspect -f '{{.Id}}' "$image") == "$expected_image" ]] || die "Image ID mismatch"
}

if [[ $action == upload ]]; then
    docker image load
    verify_image
    exit 0
fi

active_release() {
    local id
    id=$(sed -nE 's/^set \$core_release ([a-z0-9-]+);$/\1/p' "$UPSTREAM_FILE")
    [[ $id == baseline || $id =~ ^[0-9a-f]{40}-[0-9]+$ ]] || die "Unreadable active route"
    printf '%s\n' "$id"
}

read_release() {
    local id=$1
    if [[ $id == baseline ]]; then
        target_container=$BASELINE_CONTAINER
        prefix=$BASELINE_STATIC_PREFIX
        media_version=$BASELINE_MEDIA_VERSION
        fingerprint=$BASELINE_STATIC_FINGERPRINT
        parent=
    else
        [[ $id =~ ^[0-9a-f]{40}-[0-9]+$ ]] || die "Invalid release record"
        {
            IFS= read -r target_container
            IFS= read -r prefix
            IFS= read -r media_version
            IFS= read -r fingerprint
            IFS= read -r parent
        } < "$STATE_DIR/$id"
    fi

    [[ $target_container =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ &&
       $prefix =~ ^static(/releases/[0-9a-f]{40}-[0-9]+)?$ &&
       $media_version =~ ^[A-Za-z0-9_.-]*$ &&
       ( -z $fingerprint || $fingerprint =~ ^[0-9a-f]{64}$ ) ]] || die "Invalid release metadata"
}

verify_assets() {
    local asset
    for asset in posts/index.css posts/j-index.js posts/site.css; do
        [[ $(curl -fsS --max-time 10 -o /dev/null -w '%{http_code}' "$STATIC_CDN/$prefix/$asset") == 200 ]] ||
            die "Static probe failed: $prefix/$asset"
    done
}

check_http() {
    local container=$1
    docker exec "$container" python -c '
import http.client
import sys

connection = http.client.HTTPConnection("127.0.0.1", 8081, timeout=3)
connection.request("GET", sys.argv[1], headers={
    "Host": "agromega.in.ua", "X-Forwarded-Proto": "https"
})
status = connection.getresponse().status
sys.exit(0 if 200 <= status < 300 else 1)
' "$HEALTH_PATH"
}

wait_ready() {
    local container=$1 attempt
    for ((attempt=1; attempt<=20; attempt++)); do
        if check_http "$container"; then
            docker exec "$container" python manage.py shell -c \
                'from django.db import connection; cursor = connection.cursor(); cursor.execute("SELECT 1"); assert cursor.fetchone() == (1,)'
            return
        fi
        sleep 2
    done
    die "Readiness failed for $container"
}

verify_route() {
    local id=$1 response attempt
    for ((attempt=1; attempt<=10; attempt++)); do
        if response=$(curl -fsS --max-time 5 -D - -o /dev/null -w '\n%{http_code}' "$PUBLIC_URL$HEALTH_PATH") &&
           [[ ${response##*$'\n'} =~ ^2[0-9][0-9]$ ]] &&
           printf '%s\n' "$response" | tr -d '\r' | grep -Fxi "X-Agro-Core-Release: $id"; then
            return 0
        fi
        sleep 1
    done
    return 1
}

switch_route() (
    local id=$1 container=$2 next backup
    flock -w 10 9 || die "Nginx reload lock unavailable"
    next=$(mktemp "${UPSTREAM_FILE}.next.XXXXXX")
    backup=$(mktemp "${UPSTREAM_FILE}.previous.XXXXXX")
    trap 'rm -f -- "$next" "$backup"' EXIT
    cp -p "$UPSTREAM_FILE" "$backup"
    printf 'set $core_release %s;\nset $core_upstream http://%s:8081;\n' "$id" "$container" > "$next"
    chmod --reference="$UPSTREAM_FILE" "$next"
    mv -f "$next" "$UPSTREAM_FILE"
    if docker exec "$NGINX_CONTAINER" nginx -t &&
       docker exec "$NGINX_CONTAINER" nginx -s reload &&
       verify_route "$id" &&
       curl -fsS --max-time 10 "$PUBLIC_URL/" | grep -F "$STATIC_CDN/$prefix/" >/dev/null; then
        echo "Serving $id"
    else
        echo "Verification failed. Restoring preceding Nginx route." >&2
        mv -f "$backup" "$UPSTREAM_FILE"
        docker exec "$NGINX_CONTAINER" nginx -t
        docker exec "$NGINX_CONTAINER" nginx -s reload
        verify_route "$current" || die "Restored route needs operator verification"
        exit 1
    fi
) 9>"$ROUTE_LOCK"

current=$(active_release)
read_release "$current"
verify_route "$current" || die "Public route does not match saved state"
if [[ $action == rollback ]]; then
    [[ -n $parent ]] || die "No preceding release recorded"
    rollback_target=$parent
    read_release "$rollback_target"
    verify_assets
    wait_ready "$target_container"
    switch_route "$rollback_target" "$target_container"
    exit 0
fi

verify_image
[[ ! -e $STATE_DIR/$release ]] || die "Release ID already used"
name="agromega-core-$release"
fingerprint_current=$fingerprint

run_release() {
    local phase=$1
    shift
    docker run --pull=never --name "$name-$phase" --network "$NETWORK" \
        --env-file "$CORE_ENV_FILE" -e DJANGO_SETTINGS_MODULE=release_settings \
        -e "AGRO_STATIC_PREFIX=$prefix" -e "MEDIA_VERSION=$media_version" \
        "$expected_image" "$@"
}

pending=$(run_release plan python release-preflight.py migrations)
fingerprint=$(run_release fingerprint python release-preflight.py static)
[[ $fingerprint =~ ^[0-9a-f]{64}$ ]] || die "Invalid static fingerprint"
if [[ -n $pending && $allow_migrate != true ]]; then
    die "Pending migrations require approval: $pending"
fi
if [[ $fingerprint != "$fingerprint_current" && $allow_static != true ]]; then
    die "Static inputs changed or baseline fingerprint is unknown. Publication requires approval."
fi

if [[ $fingerprint != "$fingerprint_current" ]]; then
    prefix="static/releases/$release"
    media_version=$release
    # Reserve the release prefix before the first write. A partial publication
    # remains unreferenced. Retry with a new Jenkins build and release ID.
    mkdir "$STATE_DIR/$release.static"
    run_release static python manage.py collectstatic --noinput -i node_modules
else
    echo "Skipping collectstatic; keeping MEDIA_VERSION=$media_version and $prefix"
fi
verify_assets
if [[ -n $pending ]]; then
    printf 'Approved pending migrations:\n%s\n' "$pending"
    run_release migrate python manage.py migrate --noinput
    [[ -z $(run_release verify-migrations python release-preflight.py migrations) ]] ||
        die "Migrations are still pending"
else
    echo 'Skipping migrate; no pending migrations'
fi

docker run -d --pull=never --restart unless-stopped --name "$name" --network "$NETWORK" \
    --env-file "$CORE_ENV_FILE" -e DJANGO_SETTINGS_MODULE=release_settings \
    -e "AGRO_STATIC_PREFIX=$prefix" -e "MEDIA_VERSION=$media_version" \
    "${CORE_RUN_ARGS[@]}" "$expected_image" \
    daphne -b 0.0.0.0 -p 8081 -v 0 settings.asgi:application
wait_ready "$name"
printf '%s\n' "$name" "$prefix" "$media_version" "$fingerprint" "$current" > "$STATE_DIR/$release"
switch_route "$release" "$name"
