#!/usr/bin/env bash
set -euo pipefail

options=(-o BatchMode=yes -o StrictHostKeyChecking=yes)
case "${JOB_NAME:?}" in
    agromega-core-production)
        target=agro-production
        ;;
    agromega-core-production-config-staging)
        options+=(-F deploy/jenkins/local/.state/production-config-ssh)
        target=agro-production-config-staging
        ;;
    *)
        echo "Unrecognized Jenkins release job" >&2
        exit 1
        ;;
esac

exec ssh "${options[@]}" "$target" "$@"
