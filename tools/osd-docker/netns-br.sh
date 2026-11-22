#!/bin/bash
# Run tunslip6 + a command inside an unprivileged user/network namespace,
# so no sudo is needed:  the tun0 interface and the aaaa::/64 route live only
# inside this namespace.
#
#   netns-br.sh <serial-dev> -- <command...>
#   netns-br.sh /dev/ttyUSB2 -- measure.py --br c905 --nodes c918 -o run.csv
#
# Serial devices are owned by root:dialout; inside the namespace they appear
# as nobody:nobody, but opening still works because the open() is done with
# the caller's real credentials mapped to uid 0 inside.
set -euo pipefail
DEV="${1:?serial device}"; shift
[ "${1:-}" = "--" ] && shift
HERE="$(cd "$(dirname "$0")" && pwd)"
TUNSLIP="$HERE/../tunslip6"
PREFIX="${PREFIX:-aaaa::1/64}"
BAUD="${BAUD:-38400}"

exec unshare -Urn bash -c '
set -e
ip link set lo up
"$0" -B "$1" -s "$2" -v2 "$3" >/tmp/tunslip.log 2>&1 &
TS=$!
trap "kill $TS 2>/dev/null" EXIT
for i in $(seq 1 30); do ip link show tun0 >/dev/null 2>&1 && break; sleep 0.5; done
ip link show tun0 >/dev/null 2>&1 || { echo "tun0 did not come up"; cat /tmp/tunslip.log; exit 1; }
shift 4
"$@"
' "$TUNSLIP" "$BAUD" "$DEV" "$PREFIX" "$@"
