#!/usr/bin/env bash
set -euo pipefail

[[ ${RELEASE:-} =~ ^[0-9a-f]{12}-[0-9]+$ ]]
[[ ${STAGING_SSH:-} == agro-staging ]]
image="agromega-core-staging:$RELEASE"

remote() {
    ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "$STAGING_SSH" \
        bash -s -- "$1" "$RELEASE" < deploy/jenkins/staging-core.sh
}

case "${1:-}" in
    build)
        remote preflight
        context=$(mktemp -d)
        trap 'rm -rf -- "$context"' EXIT
        git -C am-core archive HEAD | tar -xf - -C "$context"
        docker buildx build --load --platform linux/amd64 --tag "$image" "$context"
        ;;
    upload)
        remote preflight
        docker image save "$image" | gzip -1 | \
            ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "$STAGING_SSH" docker image load
        ;;
    start|health|switch)
        remote "$1"
        ;;
    *)
        exit 2
        ;;
esac
