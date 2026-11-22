#!/usr/bin/env python3
"""Measure how long a node needs to become reachable again after a reset.

  netns-br.sh /dev/ttyUSB2 -- recover.py --reset /dev/ttyUSB1 --addr aaaa::221:2eff:ff00:c7d6 \
        --runs 5 --settle 120 -o recover_c7d6.csv

Each run: wait until the node answers (--settle), reset it by pulsing DTR/RTS
(the bootloader then waits ~3.6 s before it starts the application), then
ping once per second until the first reply or --timeout.  CSV: run, seconds
from reset until first ping reply (empty = timeout), seconds until first CoAP
reply.  The 3.6 s bootloader delay is part of every figure.
"""
import argparse
import csv
import subprocess
import time

import serial

COAP = "/home/pr/work/osd/github/ve/bin/coap-client"


def ping(addr):
    r = subprocess.run(["ping6", "-c", "1", "-W", "1", addr], capture_output=True, text=True)
    return r.returncode == 0


def coap(addr):
    try:
        r = subprocess.run([COAP, "-m", "get", "-B", "4", "coap://[%s]/test/hello" % addr],
                           capture_output=True, text=True, timeout=8)
        return r.returncode == 0 and r.stdout.strip() != ""
    except subprocess.TimeoutExpired:
        return False


def reset(dev):
    p = serial.Serial(dev, 38400, timeout=0.1)
    p.dtr = False; p.rts = False; time.sleep(0.1)
    p.dtr = True; p.rts = True; time.sleep(0.1)
    p.dtr = False; p.rts = False
    t = time.time()
    p.close()
    return t


def wait_up(addr, limit):
    end = time.time() + limit
    while time.time() < end:
        if ping(addr):
            return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", required=True, help="serial device of the node to reset")
    ap.add_argument("--addr", required=True)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--settle", type=int, default=120, help="quiet time after node is up, seconds")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()

    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["run", "t_reset", "ping_s", "coap_s"])
        if not wait_up(a.addr, a.timeout):
            print("node not reachable before the first run"); return
        for run in range(a.runs):
            time.sleep(a.settle)
            t0 = reset(a.reset)
            tp = tc = None
            end = t0 + a.timeout
            while time.time() < end and (tp is None or tc is None):
                if tp is None and ping(a.addr):
                    tp = time.time() - t0
                if tp is not None and tc is None and coap(a.addr):
                    tc = time.time() - t0
                time.sleep(0.5)
            w.writerow([run, "%.0f" % t0, "%.1f" % tp if tp else "", "%.1f" % tc if tc else ""])
            f.flush()
            print("run %d: ping %s s, coap %s s" % (run, "%.1f" % tp if tp else "timeout", "%.1f" % tc if tc else "timeout"), flush=True)


if __name__ == "__main__":
    main()
