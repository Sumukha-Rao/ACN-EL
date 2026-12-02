#!/bin/sh
set -eu

# The shared volume uses the dashboard's group and setgid directories.
umask 0002
# Mininet-WiFi finds the virtual radios by their entries in debugfs.
if ! mountpoint -q /sys/kernel/debug; then
    mount -t debugfs debugfs /sys/kernel/debug
fi
modprobe openvswitch
/usr/share/openvswitch/scripts/ovs-ctl --system-id=random --no-record-hostname start

exec "$@"
