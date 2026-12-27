#!/bin/sh
set -eu
systemd-analyze time
systemctl show edge.service -p ActiveState -p ExecMainStartTimestampMonotonic -p ActiveEnterTimestampMonotonic
journalctl -b -u edge.service -o short-monotonic --no-pager | head -30
