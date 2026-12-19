# AgroMega core production job

Prepared configuration. The Jenkins job and server entry point have not been
activated. The job is manual and uses the built-in executor on this Mac and its
existing workspace. To install after acceptance, create a Pipeline job from
the supplied Jenkinsfile. Restrict job editing and releases to the operator.
The full core commit SHA selects the archived build inputs. Production builds
use linux/amd64, compile Ukrainian translations and build frontend assets.
Only the app image is delivered through SSH. Upstream build dependencies still
use their configured repositories.

## Server integration to verify before installation

- Verify the network, live mounts, env file path, Docker path and effective
  settings on the Droplet. Copy the example config into a root-managed file at
  /etc/agromega/core-release.conf and provision its durable state directory.
  Confirm free disk for archive and extracted image, and measure peak RAM for
  both web containers. Set both minimums in the server config.
- Provision a dedicated SSH identity pinned to the verified host key and alias
  agro-production. Bind the key to the installed, root-managed
  release-server.sh forced command with SSH forwarding disabled. The account
  needs Docker and the named directories and locks. Docker control grants
  broad access to the host. Treat Jenkins and its image uploads as privileged.
  Keep runtime credentials in the existing protected host file. Confirm the
  Spaces writer can create the new release prefix and the CDN can read it.
- In the existing core proxy location, preserve headers and timeouts. Include
  /src/core-release/upstream.conf, use the existing Docker DNS resolver or
  configure the Docker DNS resolver in the appropriate scope, and route via
  proxy_pass to $core_upstream. Set X-Agro-Core-Release from $core_release on
  all responses for the probe path. Define the baseline include outside the
  image using upstream.conf.example, and update the image's source config so
  the include survives recreation. Verify the health path actually traverses
  the intended core proxy.
- Stage the first Nginx integration with nginx -t and graceful reload. Verify
  baseline public HTTP, HTTPS, community routing, existing asset URLs, and
  both ACME challenge paths. Have the TLS deploy hook acquire the same reload
  lock before its nginx -t and reload. Retain the original Nginx config as the
  operator recovery path.
- Record the baseline MEDIA_VERSION from the existing container. If the
  active Spaces assets cannot be tied to a verified fingerprint, leave it
  blank. The first job will require explicit static publication authorization.
  Inspect hard-coded and relative paths in rendered HTML, CSS and JS. The
  release-specific prefix covers Django-generated asset URLs. The existing
  static prefix remains available for legacy references and community routing.

## Release and rollback behavior

Deploy defaults both write options to off. The server calculates a Django
migration plan and fingerprints resolved static files before making either
write. A needed action with its option disabled stops deployment before
routing changes. Allow only a reviewed migration compatible with both web
versions and the current search worker. If static is unchanged, the candidate
inherits the prior Spaces prefix and MEDIA_VERSION. A changed or unknown
fingerprint requires approval and publishes into a new reserved prefix.
The app never collects into the legacy prefix. Validate the entire asset
build and representative public paths on a separate Spaces staging target
before enabling production.

The host serializes preparation and switching with flock. It checks the
loaded image ID, public asset probes, candidate HTTP and DB connectivity,
Nginx configuration, and the public release header and homepage static prefix.
A failed switch attempts to restore the prior Nginx route. Rollback follows
the active release's recorded predecessor and checks its existing container
and assets. Keep images, containers, prefixes and release records. A retry
after a partial write gets a new Jenkins build ID. DB migrations are forward
only for this workflow. Review image, schema and index compatibility before
rolling back after migrations. The search worker stays on its existing image.

Before production use, rehearse this exact configuration against isolated
staging, including a Spaces test prefix, both branches of the optional
steps, failed verification with auto-restore, manual rollback and an interrupted
switch. The earlier local rehearsal used Nginx-backed files. Require a
separate authorization to connect or activate the production job.
