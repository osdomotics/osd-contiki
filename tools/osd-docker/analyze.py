#!/usr/bin/env python3
"""Summarise a measure.py CSV (and optionally a sniffer pcap).

  analyze.py run1/baseline1.csv [--pcap run1/sniff_ch14.pcap] [--gap 120]

Per node: ping/CoAP success rate, rtt median/p95, longest outage, and the
number of outages (>= --gap seconds without a successful CoAP reply).
Border router rows give neighbour / route counts over time.
The pcap summary counts RPL ICMPv6 messages (DIS/DIO/DAO/DAO-ACK) per sender
from the unencrypted 6LoWPAN frames via tshark.
"""
import argparse
import csv
import statistics
import subprocess
import collections
import os
import struct
import tempfile


def nofcs_copy(path):
    """sniff.py wrote link type 195 with a fake zero FCS, which makes wireshark
    mark every frame 'Bad FCS' and skip the 6LoWPAN payload.  Return a temp
    copy with link type 230 (no FCS) and the 2 fake bytes removed."""
    d = open(path, "rb").read()
    if struct.unpack("<I", d[20:24])[0] != 195:
        return path
    out = bytearray(d[:24]); out[20:24] = struct.pack("<I", 230)
    i = 24
    while i + 16 <= len(d):
        ts, us, l, ol = struct.unpack("<IIII", d[i:i + 16])
        out += struct.pack("<IIII", ts, us, l - 2, ol - 2) + d[i + 16:i + 16 + l - 2]
        i += 16 + l
    tmp = tempfile.NamedTemporaryFile(suffix=".pcap", delete=False)
    tmp.write(out); tmp.close()
    return tmp.name


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * p))] if v else float("nan")


def outages(ts, gap):
    """ts: sorted timestamps of successes. Return list of (start, length)."""
    out = []
    for a, b in zip(ts, ts[1:]):
        if b - a >= gap:
            out.append((a, b - a))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--pcap")
    ap.add_argument("--gap", type=int, default=120)
    a = ap.parse_args()

    rows = list(csv.DictReader(open(a.csv)))
    t0 = float(rows[0]["t"]); t1 = float(rows[-1]["t"])
    print("duration %.0f s, %d rows" % (t1 - t0, len(rows)))
    by = collections.defaultdict(list)
    for r in rows:
        by[(r["node"], r["kind"])].append(r)
    print("%-6s %-5s %5s %8s %9s %9s  %s" % ("node", "kind", "n", "ok%", "rtt_med", "rtt_p95", "outages>=%ds (start s, len s)" % a.gap))
    for (node, kind), rs in sorted(by.items()):
        if kind == "br":
            continue
        ok = [r for r in rs if r["ok"] == "1"]
        rtt = [float(r["value"]) for r in ok if r["value"]] if kind == "ping" else [float(r["elapsed"]) * 1000 for r in ok]
        oks = [float(r["t"]) for r in ok]
        # count leading/trailing silence as outage as well
        edge = [t0] + oks + [t1]
        o = outages(edge, a.gap)
        print("%-6s %-5s %5d %7.1f%% %8.0fms %8.0fms  %s" % (
            node, kind, len(rs), 100.0 * len(ok) / len(rs),
            statistics.median(rtt) if rtt else float("nan"), pct(rtt, 0.95),
            ", ".join("(%d,%d)" % (s - t0, l) for s, l in o) or "-"))
    br = [r for r in rows if r["kind"] == "br"]
    if br:
        print("\nborder router samples (t, value):")
        for r in br[:: max(1, len(br) // 12)]:
            print("  %5.0f  %s" % (float(r["t"]) - t0, r["value"]))

    if a.pcap:
        print("\nsniffer:", a.pcap)
        q = ["tshark", "-r", nofcs_copy(a.pcap), "-Y", "icmpv6.type==155 || icmpv6.type==133", "-T", "fields",
             "-e", "wpan.src64", "-e", "icmpv6.type", "-e", "icmpv6.code"]
        try:
            out = subprocess.run(q, capture_output=True, text=True).stdout
        except FileNotFoundError:
            print("  tshark not found"); return
        names = {("155", "0"): "DIS", ("155", "1"): "DIO", ("155", "2"): "DAO", ("155", "3"): "DAO-ACK", ("133", "0"): "RS"}
        c = collections.Counter()
        for l in out.splitlines():
            f = l.split("\t")
            if len(f) >= 3:
                c[(f[0][-5:], names.get((f[1], f[2]), f[1] + "/" + f[2]))] += 1
        for (src, kind), n in sorted(c.items()):
            print("  %-6s %-8s %d" % (src, kind, n))


if __name__ == "__main__":
    main()
