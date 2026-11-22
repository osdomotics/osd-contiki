#!/bin/bash
# Build an osd-contiki example inside a container (no avr-gcc on the host).
#
#   tools/osd-docker/oc.sh image
#   tools/osd-docker/oc.sh build <example-dir> [PART] [make-vars...]
#       e.g. tools/osd-docker/oc.sh build examples/osd/rpl-border-router 0
#            tools/osd-docker/oc.sh build examples/osd/merkurboard 0 \
#                 CFLAGS+=-DIEEE802154_CONF_PANID=0x5E57
#   tools/osd-docker/oc.sh flash <hexfile> <serial-device> [baud]
#
# The working tree is copied (git-untracked build products are not used or
# modified), built in a throw-away container directory, and the result is
# written to $OUT (default: <repo>/../../dumps/build/<example>-<PART>.hex).
# Hex files are "-combined" images for the bootloader (partition PART).

set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
IMAGE=osd-contiki-build
OUT="${OUT:-$REPO/../../dumps/build}"
BL_DATE="${BL_DATE:-2020-07-14 12:00:00}"

run() {
    docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
        "$@"
}

case "${1:-}" in
    image)
        docker build -t "$IMAGE" "$REPO/tools/osd-docker"
        ;;
    build)
        ex="${2:?example dir}"; part="${3:-0}"; shift 3 || shift $#
        # PROG=<name> picks one program if the Makefile builds several
        name="$(basename "$ex")${PROG:+-$PROG}${TAG:+-$TAG}-$part"
        mkdir -p "$OUT"
        # PATCH=<file.patch> is applied (patch -p1, repo root) to the throw-away
        # copy only, so experiments do not touch the working tree.  TAG=<x> names the hex.
        pmount=(); pcmd=true
        if [ -n "${PATCH:-}" ]; then
            pmount=(-v "$(readlink -f "$PATCH"):/patch.diff:ro"); pcmd="patch -p1 -d /tmp/c < /patch.diff"
        fi
        run "${pmount[@]}" -v "$REPO:/repo:ro" -v "$(cd "$OUT" && pwd):/out" "$IMAGE" bash -c "
            set -e
            mkdir /tmp/c && cd /tmp/c
            # copy working tree (tracked + untracked, no build products, no .git)
            tar -C /repo --exclude=.git --exclude='*.o' --exclude='*.a' --exclude='obj_*' \
                --exclude='*.osd-merkur-256.[0-9]*' -cf - . | tar -xf -
            $pcmd
            cd '$ex'
            exe='${PROG:-}'
            [ -n \"\$exe\" ] || exe=\$(sed -n 's/^EXE *= *//p; s/^CONTIKI_PROJECT *= *//p' Makefile | head -1 | cut -d' ' -f1)
            [ -n \"\$exe\" ] || exe=\$(basename \$(ls *.c | head -1) .c)
            faketime '$BL_DATE' make TARGET=osd-merkur-256 BOOTLOADER_PARTITION=$part \
                \$exe.osd-merkur-256.$part-combined.hex $* > /out/$name.log 2>&1 \
                || { tail -40 /out/$name.log; exit 1; }
            avr-size \$exe.osd-merkur-256.$part
            cp \$exe.osd-merkur-256.$part-combined.hex /out/$name.hex
        "
        echo "-> $OUT/$name.hex"
        ;;
    flash)
        hex="${2:?hex file}"; dev="${3:?serial device}"; baud="${4:-57600}"
        run --device="$dev" -v "$(cd "$(dirname "$hex")" && pwd):/h:ro" "$IMAGE" \
            avrdude -p m256rfr2 -c stk500v2 -P "$dev" -b "$baud" -D \
                    -U "flash:w:/h/$(basename "$hex"):i"
        ;;
    *)
        sed -n '2,15p' "$0"; exit 1 ;;
esac
