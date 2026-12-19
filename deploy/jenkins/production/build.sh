#!/usr/bin/env bash
set -euo pipefail

[[ ${RELEASE_ID:?} =~ ^[0-9a-f]{40}-[0-9]+$ ]]
context=$(mktemp -d)
trap 'rm -rf -- "$context"' EXIT
git -C am-core archive "${RELEASE_ID%-*}" | tar -xf - -C "$context"
cp deploy/jenkins/production/release_settings.py "$context/"
cp deploy/jenkins/local/release-preflight.py "$context/"
cat >> "$context/Dockerfile" <<'DOCKERFILE'

RUN npm --prefix frontend ci \
    && npm --prefix frontend run build:static \
    && rm -rf frontend/node_modules \
    && django-admin compilemessages -l uk
DOCKERFILE

docker buildx build --load --platform linux/amd64 \
    --tag "agromega-core-release:$RELEASE_ID" "$context"
