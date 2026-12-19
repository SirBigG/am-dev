#!/usr/bin/env bash
set -euo pipefail

[[ ${JOB_NAME:?} == agromega-core-production ]]
[[ ${RELEASE_ID:?} =~ ^[0-9a-f]{40}-[0-9]+$ && ${IMAGE_ID:?} =~ ^sha256:[0-9a-f]{64}$ ]]
repository=127.0.0.1:15000/agromega/core
tag="$repository:$RELEASE_ID"
curl -fsS --max-time 5 http://127.0.0.1:15000/v2/ >/dev/null
docker tag "agromega-core-release:$RELEASE_ID" "$tag"
result=$(docker push "$tag")
printf '%s\n' "$result"
digest=$(awk '$2 == "digest:" {print $3}' <<< "$result")
[[ $digest =~ ^sha256:[0-9a-f]{64}$ ]]
bash "$(dirname "$0")/pull-through-tunnel.sh" "registry-core-pull $RELEASE_ID $digest $IMAGE_ID"
