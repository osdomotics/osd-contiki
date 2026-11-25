#!/usr/bin/env python3
"""Long-running disturbance test.  Run inside netns-br.sh (needs tun0).

  netns-br.sh /dev/ttyUSB2 -- chaos.py --hours 4 \
        --node c918=/dev/ttyUSB0 --node c7d6=/dev/ttyUSB1 -o chaos.csv

Every --period seconds one randomly chosen board is kept off the network for
--down seconds: it is reset every 2 s, so it never gets past the bootloader
(whose timeout is ~3.6 s), then left alone.  Before and
after, a probe loop pings every node once per --probe seconds.  Events and
probe results go to one CSV:

  t, event, node, value
  probe: value = 1/0 (ping answered)
  down / up: board put into / released from reset
  back: seconds from release until the node answered again (incl. ~3.6 s
        bootloader delay)

A DTR pulse resets the board (the reset line is coupled to DTR on these
adapters); it is NOT a held level, so "down" is done by repeating the pulse.
The border router is never reset (it is the gateway).
"""
import argparse
import csv
import random
import subprocess
import threading
import time

import serial


def ping(addr, w=2):
    return subprocess.run(["ping6", "-c", "1", "-W", str(w), addr],
                          capture_output=True).returncode == 0


def addr(prefix, nid):
    return "%s::221:2eff:ff00:%s" % (prefix, nid)


class Board:
    def __init__(self, nid, dev, uartlog=None):
        self.nid, self.dev = nid, dev
        # one persistent port: opening it resets the board once (as every
        # pulse used to), and a reader thread can log the UART meanwhile
        self.port = serial.Serial(dev, 38400, timeout=0.2)
        self.plock = threading.Lock()
        if uartlog:
            threading.Thread(target=self._reader, args=(uartlog,), daemon=True).start()

    def _reader(self, path):
        with open(path, "a", buffering=1) as out:
            buf = b""
            while True:
                try:
                    with self.plock:
                        chunk = self.port.read(256)
                except (serial.SerialException, OSError):
                    time.sleep(1)
                    continue
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    out.write("%.3f %s\n" % (time.time(), line.decode("latin-1").rstrip()))
                if not chunk:
                    time.sleep(0.05)

    def pulse(self):
        with self.plock:
            p = self.port
            p.dtr = False; p.rts = False; time.sleep(0.1)
            p.dtr = True; p.rts = True; time.sleep(0.1)
            p.dtr = False; p.rts = False

    def hold(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.pulse()
            time.sleep(2)

    def release(self):
        self.pulse()                     # one last reset, then it boots normally
        return time.time()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", default="aaaa")
    ap.add_argument("--node", action="append", required=True, help="id=/dev/ttyUSBx (repeat)")
    ap.add_argument("--hours", type=float, default=4)
    ap.add_argument("--period", type=int, default=900, help="seconds between disturbances")
    ap.add_argument("--down", type=int, default=120, help="seconds a board stays in reset")
    ap.add_argument("--probe", type=int, default=15)
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--uartlog", help="directory: log each board's UART to <dir>/<id>.log")
    a = ap.parse_args()

    boards = []
    for n in a.node:
        nid, dev = n.split("=")
        boards.append(Board(nid, dev, "%s/%s.log" % (a.uartlog, nid) if a.uartlog else None))
    lock = threading.Lock()
    f = open(a.out, "w", newline="")
    w = csv.writer(f)
    w.writerow(["t", "event", "node", "value"])

    def log(ev, node, val=""):
        with lock:
            w.writerow(["%.0f" % time.time(), ev, node, val]); f.flush()

    stop = time.time() + a.hours * 3600
    down = {}                 # nid -> release time, None while held
    waiting = {}              # nid -> release time, waiting for first answer

    def prober():
        while time.time() < stop:
            t0 = time.time()
            for b in boards:
                ok = ping(addr(a.prefix, b.nid))
                log("probe", b.nid, int(ok))
                if ok and b.nid in waiting:
                    log("back", b.nid, "%.1f" % (time.time() - waiting.pop(b.nid)))
            time.sleep(max(0, a.probe - (time.time() - t0)))

    threading.Thread(target=prober, daemon=True).start()
    nxt = time.time() + 600     # 10 min undisturbed first
    while time.time() < stop:
        if time.time() >= nxt:
            b = random.choice(boards)
            log("down", b.nid); b.hold(a.down)
            t = b.release(); waiting[b.nid] = t
            log("up", b.nid)
            nxt = time.time() + a.period
        time.sleep(1)
    time.sleep(a.probe * 3)
    f.close()


if __name__ == "__main__":
    main()
