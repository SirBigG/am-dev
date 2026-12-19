#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p .state/route
for key in client host; do
    if [[ ! -f .state/$key ]]; then
        ssh-keygen -q -t ed25519 -N '' -f ".state/$key"
    fi
done
printf '[127.0.0.1]:22272 %s\n' "$(cut -d ' ' -f 1,2 .state/host.pub)" > .state/known_hosts
cat > .state/ssh_config <<CONFIG
Host agro-staging
    HostName 127.0.0.1
    Port 22272
    User root
    IdentityFile "$PWD/.state/client"
    UserKnownHostsFile "$PWD/.state/known_hosts"
    GlobalKnownHostsFile /dev/null
    IdentitiesOnly yes
    ProxyCommand none
CONFIG
if [[ ! -f .state/route/core.conf ]]; then
    cat > .state/route/core.conf <<'NGINX'
set $core_upstream http://agro-staging-baseline:80;
set $core_release baseline;
NGINX
fi
if [[ ! -f .state/core.env ]]; then
    cat > .state/core.env <<ENV
SECRET_KEY=$(openssl rand -hex 32)
POSTGRES_PASSWORD=$(openssl rand -hex 24)
POSTGRES_USER=staging
POSTGRES_DB=staging
POSTGRES_HOST=agro-staging-db
POSTGRES_PORT=5432
ALLOWED_HOSTS=localhost,127.0.0.1
FORUM_BASE_URL=http://localhost:18081/forum
SITE_URL=http://localhost:18081
ENABLE_ANALYTICS=0
ENABLE_ADVERTS=0
USE_IMGPROXY=0
ENV
fi
docker compose up -d --build
docker compose exec -T staging bash -se <<'REMOTE'
for ((attempt=0; attempt<30; attempt++)); do
    if docker info >/dev/null 2>&1; then break; fi
    sleep 2
done
docker info >/dev/null
docker image inspect nginx:alpine >/dev/null 2>&1 || docker pull nginx:alpine
docker image inspect postgres:15-alpine >/dev/null 2>&1 || docker pull postgres:15-alpine
docker network inspect agro-staging-only >/dev/null 2>&1 || docker network create --internal agro-staging-only
docker container inspect agro-staging-db >/dev/null 2>&1 ||
    docker run -d --name agro-staging-db --network agro-staging-only \
        --env-file /staging/core.env postgres:15-alpine
docker container inspect agro-staging-baseline >/dev/null 2>&1 ||
    docker run -d --name agro-staging-baseline --network agro-staging-only nginx:alpine \
        sh -c 'mkdir -p /usr/share/nginx/html/api/schema; echo staging-baseline > /usr/share/nginx/html/api/schema/index.html; exec nginx -g "daemon off;"'
docker container inspect agro-staging-nginx >/dev/null 2>&1 ||
    docker run -d --name agro-staging-nginx --network bridge -p 18081:8080 \
        -v /etc/staging-nginx.conf:/etc/nginx/conf.d/default.conf:ro \
        -v /staging/route:/etc/agro-route:ro nginx:alpine sh -c 'sleep 2; exec nginx -g "daemon off;"'
docker network connect agro-staging-only agro-staging-nginx 2>/dev/null ||
    docker inspect -f '{{with index .NetworkSettings.Networks "agro-staging-only"}}{{.NetworkID}}{{end}}' agro-staging-nginx | grep -q .
REMOTE
