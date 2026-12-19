# AgroMega core staging release

Use a local Jenkins LTS controller with Pipeline and Pipeline Graph View.
Create a Pipeline job, select **Pipeline script from SCM**, set the integration
workspace repository and use `deploy/jenkins/Jenkinsfile` as the script path.
The checkout must also initialize the `am-core` submodule. Install or
configure Docker Buildx on the Jenkins executor. Start releases manually.
The build uses the checked-out core commit and excludes untracked files.

On macOS configure the `agro-staging` SSH alias for the isolated staging host
and verify its host key for the Jenkins executor's account. Give that account
access to the staging Docker Engine and the directory containing the upstream
file. Docker Engine access grants broad control over that host.

The staging host needs Docker, Bash, curl and flock. Create
`/etc/agromega/staging-core.conf` under administrator control with these settings.

```bash
ENVIRONMENT=staging
EXPECTED_HOSTNAME=actual-staging-hostname
NGINX_CONTAINER=staging-nginx
NETWORK=staging-network
UPSTREAM_FILE=/actual/staging/nginx/core-upstream.conf
CORE_ENV_FILE=/actual/staging/core.env
HEALTH_HOST=actual-staging-domain
HEALTH_PATH=/actual-readiness-path/
PUBLIC_HEALTH_URL=https://actual-staging-domain/actual-readiness-path/
CORE_RUN_ARGS=()
```

Use the existing staging runtime settings. Put required staging volume mounts
and other Docker flags in `CORE_RUN_ARGS`. Keep credentials in the host's
protected environment file. Confirm two core instances can run concurrently.

Inside the staging Nginx core location, include the upstream file through a
**directory mount** so atomic replacement is visible to Nginx. Initialize the
file with `set $core_upstream http://CURRENT_CORE:8081;` and
`set $core_release baseline;`. Use the Docker DNS resolver and
`proxy_pass $core_upstream;`. Set
`add_header X-Agro-Core-Release $core_release always;` in that location.
Use a non-cached health URL that returns 2xx when core can serve traffic.
The public verification checks the release header to detect a response from
the previous routing configuration.

Run the first pilot against an already-compatible staging schema and static
assets. The job starts Daphne directly. Coordinate migration and static
publication separately before deploying a release that needs them. The job
keeps existing images and containers. To reverse a successful switch, restore
the previous upstream file, validate Nginx and reload it.
