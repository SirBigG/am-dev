# Private AgroMega registry

Use CNCF Distribution next to the existing stack. The registry shares the
Docker network with Nginx and publishes no host port. The /v2/ route on the
existing HTTPS virtual host reuses its TLS certificate. Registry data lives
in a named volume. Keep the bcrypt htpasswd file under a protected deployment
directory and store the client credentials in Jenkins or Docker's credential
store. Built-in htpasswd authenticates registry users but grants the same
repository access to all of them. A separate authorization layer is required
before issuing credentials to read-only consumers.

Provisioning requires sudo on the Droplet. Verify Docker Compose availability,
pin the registry image digest, start the registry, then validate the candidate
Nginx config under the shared reload lock. Verify unauthenticated /v2/ returns
401, then authenticate and push/pull a non-release probe image. Confirm the
existing web, community and ACME routes through Nginx after reload.

Keep application release and registry adoption separate. For a later Jenkins
change, push by unique tag, obtain the registry digest, and have the existing
forced-command deployment user request a pull by digest. Pin the registry host
and repository in the handler, then verify the resolved image ID before
deployment. Retain the SSH archive path until a registry-backed test and
rollback pass. Do not expose the registry port directly on the host.
