#!/bin/sh
set -eu
mkdir -p /root/.ssh
install -m 600 /staging/client.pub /root/.ssh/authorized_keys
/usr/sbin/sshd -h /staging/host -o PasswordAuthentication=no \
    -o KbdInteractiveAuthentication=no -o PermitRootLogin=prohibit-password \
    -o AllowTcpForwarding=no -o X11Forwarding=no
exec dockerd-entrypoint.sh dockerd --host=unix:///var/run/docker.sock
