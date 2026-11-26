#!/bin/bash
# Run tunslip6 + a command inside an unprivileged user/network namespace,
# so no sudo is needed:  the tun0 interface and the aaaa::/64 route live only
# inside this namespace.
#
#   netns-br.sh <serial-dev> -- <command...>
#   netns-br.sh /dev/ttyUSB2 -- measure.py --br c905 --nodes c918 -o run.csv
#
# Env: PREFIX (default aaaa::1/64), BAUD (default 38400), TUNLOG (default
# /tmp/tunslip.log), TUNLOG_TS=1 prefixes every log line with the epoch time.  tunslip6 is started in the background; the command runs
# once tun0 exists, tunslip6 is stopped when the command ends.
set -euo pipefail
DEV="${1:?serial device}"; shift
[ "${1:-}" = "--" ] && shift
HERE="$(cd "$(dirname "$0")" && pwd)"

export TUNSLIP="$HERE/../tunslip6"
export TS_DEV="$DEV"
export TS_PREFIX="${PREFIX:-aaaa::1/64}"
export TS_BAUD="${BAUD:-38400}"
export TS_LOG="${TUNLOG:-/tmp/tunslip.log}"
export TS_STAMP="${TUNLOG_TS:-0}"

exec unshare -Urn bash -c '
set -e
ip link set lo up
if [ "$TS_STAMP" = 1 ]; then
    # process substitution keeps $! = tunslip6 (not the awk)
    "$TUNSLIP" -B "$TS_BAUD" -s "$TS_DEV" -v2 "$TS_PREFIX" > >(gawk '"'"'{ printf "%d %s\n", systime(), $0; fflush() }'"'"' >"$TS_LOG") 2>&1 &
    TS=$!
else
    "$TUNSLIP" -B "$TS_BAUD" -s "$TS_DEV" -v2 "$TS_PREFIX" >"$TS_LOG" 2>&1 &
    TS=$!
fi
trap "kill $TS 2>/dev/null" EXIT
for i in $(seq 1 30); do ip link show tun0 >/dev/null 2>&1 && break; sleep 0.5; done
ip link show tun0 >/dev/null 2>&1 || { echo "tun0 did not come up"; cat "$TS_LOG"; exit 1; }
"$@"
' bash "$@"
