#!/usr/bin/env python3
"""Probe merkurboard nodes through the border router and log to CSV.

  measure.py --prefix aaaa --nodes c918,c7d6 --interval 10 --duration 1800 -o run1.csv

For every node and round:  ping6 (1 packet) and a CoAP GET of /test/hello
(or --coap-path).  The border router's web page (http://[br]/) is fetched
every --routes-every seconds and the routes/neighbour counts are logged.

Node address = <prefix>::221:2eff:ff00:<id>   (EUI64 00:21:2e:ff:ff:00:<id>,
universal/local bit flipped as Contiki does).
"""
import argparse
import csv
import re
import subprocess
import time
import urllib.request

COAP = "/home/pr/work/osd/github/ve/bin/coap-client"


def addr(prefix, nid):
    nid = nid.replace(":", "").lower().rjust(4, "0")
    return "%s::221:2eff:ff00:%s" % (prefix, nid)


def ping(a, timeout=5):
    t0 = time.time()
    r = subprocess.run(["ping6", "-c", "1", "-W", str(timeout), a],
                       capture_output=True, text=True)
    m = re.search(r"time=([\d.]+) ms", r.stdout)
    return (float(m.group(1)) if m else None), time.time() - t0


def coap(a, path, timeout=10):
    t0 = time.time()
    try:
        r = subprocess.run([COAP, "-m", "get", "-B", str(timeout), "coap://[%s]/%s" % (a, path)],
                           capture_output=True, text=True, timeout=timeout + 5)
        ok = r.returncode == 0 and r.stdout.strip() != ""
    except subprocess.TimeoutExpired:
        ok = False
    return ok, time.time() - t0


def routes(br):
    """Parse the border router status page: neighbours and routes are in <pre> blocks."""
    try:
        html = urllib.request.urlopen("http://[%s]/" % br, timeout=10).read().decode("latin1")
    except Exception as e:
        return None, None, repr(e)[:60]
    parts = html.split("Routes")
    nbr = len(set(re.findall(r"fe80::[0-9a-f:]+", parts[0])))
    rt = len(re.findall(r"/128 \(via", parts[1])) if len(parts) > 1 else 0
    return nbr, rt, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", default="aaaa")
    ap.add_argument("--br", required=True, help="border router id, e.g. c905")
    ap.add_argument("--nodes", required=True, help="comma separated ids")
    ap.add_argument("--interval", type=int, default=10)
    ap.add_argument("--duration", type=int, default=1800)
    ap.add_argument("--coap-path", default="test/hello")
    ap.add_argument("--routes-every", type=int, default=60)
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()

    nodes = [(n, addr(a.prefix, n)) for n in a.nodes.split(",")]
    br = addr(a.prefix, a.br)
    end = time.time() + a.duration
    last_routes = 0
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "node", "kind", "ok", "value", "elapsed"])
        while time.time() < end:
            round_start = time.time()
            for nid, ad in nodes:
                rtt, el = ping(ad)
                w.writerow(["%.0f" % time.time(), nid, "ping", int(rtt is not None), rtt if rtt is not None else "", "%.2f" % el])
                ok, el = coap(ad, a.coap_path)
                w.writerow(["%.0f" % time.time(), nid, "coap", int(ok), "", "%.2f" % el])
            if time.time() - last_routes >= a.routes_every:
                last_routes = time.time()
                n, r, err = routes(br)
                w.writerow(["%.0f" % time.time(), a.br, "br", int(n is not None), "nbr=%s routes=%s %s" % (n, r, err), ""])
            f.flush()
            time.sleep(max(0, a.interval - (time.time() - round_start)))


if __name__ == "__main__":
    main()
