#!/usr/bin/env bash
set -euo pipefail

ssh_release="$(dirname "$0")/ssh-release.sh"
deploy="deploy ${RELEASE_ID:?} ${IMAGE_ID:?} ${MIGRATE_ALLOWED:?} ${STATIC_ALLOWED:?} ${SOURCE_RELEASE_ID:?}"
status_command="status $RELEASE_ID $IMAGE_ID"

bash "$ssh_release" "$deploy" &
client=$!
trap 'kill "$client" 2>/dev/null || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

check_release() {
    local output
    if output=$(bash "$ssh_release" "$status_command" 2>&1); then
        printf '%s\n' "$output"
        return 0
    fi
    return 1
}

while kill -0 "$client" 2>/dev/null; do
    for ((elapsed=0; elapsed<20; elapsed++)); do
        kill -0 "$client" 2>/dev/null || break
        sleep 1
    done
    if kill -0 "$client" 2>/dev/null && check_release; then
        # The read-only check held the release lock and verified the cutover.
        # Close the original client if it is still waiting for EOF.
        if kill "$client" 2>/dev/null; then
            wait "$client" 2>/dev/null || true
            trap - EXIT
            echo "Confirmed the release through a separate SSH connection."
            exit 0
        fi
    fi
done

if wait "$client"; then
    deploy_status=0
else
    deploy_status=$?
fi
trap - EXIT
if [[ $deploy_status == 255 ]]; then
    for attempt in 1 2 3; do
        if check_release; then
            echo "The deploy connection ended early; the release is verified."
            exit 0
        fi
        if [[ $attempt != 3 ]]; then sleep 5; fi
    done
    echo "Unable to verify the requested release after SSH transport failed." >&2
fi
exit "$deploy_status"
