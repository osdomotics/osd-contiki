#!/usr/bin/env python3
"""Capture IEEE 802.15.4 frames from a merkurboard running examples/sensniff.

  sniff.py -d /dev/ttyUSB2 -c 15 -t 60 -o ch15.pcap     one channel, 60 s
  sniff.py -d /dev/ttyUSB2 --scan -t 120 -o scan        hop 11..26, 120 s each
                                                        -> scan_ch11.pcap ...

pcap link type 195 (IEEE 802.15.4 with FCS). Frames carry their CRC from the
radio's footer; the sensniff firmware sends the frame without FCS, so the
FCS is appended as zeroes. Wireshark/tshark: disable the FCS check
(`-o wpan.fcs_ok:FALSE`) or use link type 230 (set via --nofcs).

Output also holds a per-channel summary of (PAN id, src, count, mean RSSI).
"""
import argparse
import struct
import sys
import time

import serial

MAGIC = bytes((0xC1, 0x1F, 0xFE, 0x72))
VERSION = 2
CMD_FRAME, CMD_CHANNEL, CMD_CH_MIN, CMD_CH_MAX, CMD_ERR = 0x00, 0x01, 0x02, 0x03, 0x7F
CMD_GET_CHANNEL, CMD_SET_CHANNEL = 0x81, 0x84
LINKTYPE_NOFCS, LINKTYPE_FCS = 230, 195


def pcap_header(link):
    return struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, link)


class Sniffer:
    def __init__(self, dev, baud, boot_wait=0.0, reset=False):
        """reset=True pulses DTR/RTS at open (needed for boards with RTS wired);
        the default opens without touching the lines, which is what the
        battery powered RX/TX-only sniffer needs: a reset would drop it into
        the bootloader and it would stay there."""
        self.dev, self.baud = dev, baud
        self.p = serial.Serial()
        self.p.port, self.p.baudrate, self.p.timeout = dev, baud, 0.2
        if not reset:
            self.p.dtr = False; self.p.rts = False
        self.p.open()
        self.buf = bytearray()
        time.sleep(boot_wait)
        self.p.reset_input_buffer()

    def cmd(self, cmd, data=b""):
        pkt = MAGIC + bytes((VERSION, cmd))
        if cmd == CMD_SET_CHANNEL:
            pkt += struct.pack(">H", len(data)) + data
        self.p.write(pkt)

    def set_channel(self, ch, tries=5):
        for _ in range(tries):
            self.cmd(CMD_SET_CHANNEL, bytes((ch,)))
            end = time.time() + 1
            while time.time() < end:
                for kind, payload in self.poll():
                    if kind == CMD_CHANNEL:
                        return payload[0]
        raise RuntimeError("no answer to set_channel(%d)" % ch)

    def poll(self):
        """Return list of (cmd, payload) read so far."""
        try:
            self.buf += self.p.read(4096)
        except (serial.SerialException, OSError):
            # adapter hiccup: reopen WITHOUT toggling DTR/RTS (that would reset the board)
            time.sleep(1)
            try:
                self.p.close()
            except Exception:
                pass
            for _ in range(30):
                try:
                    self.p = serial.Serial()
                    self.p.port, self.p.baudrate, self.p.timeout = self.dev, self.baud, 0.2
                    self.p.dtr = False; self.p.rts = False
                    self.p.open()
                    break
                except (serial.SerialException, OSError):
                    time.sleep(2)
        out = []
        while True:
            i = self.buf.find(MAGIC)
            if i < 0:
                del self.buf[:-3]
                break
            if len(self.buf) < i + 8:
                del self.buf[:i]
                break
            ver, cmd, ln = self.buf[i + 4], self.buf[i + 5], struct.unpack(">H", self.buf[i + 6:i + 8])[0]
            if ver != VERSION or ln > 200:
                del self.buf[:i + 4]
                continue
            if len(self.buf) < i + 8 + ln:
                del self.buf[:i]
                break
            out.append((cmd, bytes(self.buf[i + 8:i + 8 + ln])))
            del self.buf[:i + 8 + ln]
        return out


def parse_mhr(f):
    """Return (frame_type, pan, src) or None; minimal 802.15.4-2006 parse.
    Truncated or corrupt frames (the radio delivers some) give None."""
    try:
        return _parse_mhr(f)
    except IndexError:
        return None


def _parse_mhr(f):
    if len(f) < 3:
        return None
    fc = f[0] | (f[1] << 8)
    ftype, dam, sam, pancomp = fc & 7, (fc >> 10) & 3, (fc >> 14) & 3, (fc >> 6) & 1
    i = 3
    pan = None
    if dam:
        pan = f[i] | (f[i + 1] << 8); i += 2
        i += 2 if dam == 2 else 8
    src = None
    if sam:
        if not pancomp:
            if pan is None:
                pan = f[i] | (f[i + 1] << 8)
            i += 2
        src = f[i:i + (2 if sam == 2 else 8)]
    return ftype, pan, (src[::-1].hex() if src else None)


def capture(s, seconds, out, link, stats, rssi_log=None):
    end = time.time() + seconds
    n = 0
    while time.time() < end:
        for cmd, pl in s.poll():
            if cmd != CMD_FRAME or len(pl) < 3:
                continue
            frame, rssi = pl[:-2], pl[-2]
            rssi = rssi - 256 if rssi > 127 else rssi
            now = time.time()
            data = frame + (b"\0\0" if link == LINKTYPE_FCS else b"")
            if out:
                out.write(struct.pack("<IIII", int(now), int((now % 1) * 1e6), len(data), len(data)) + data)
                out.flush()
            n += 1
            if rssi_log is not None:
                m0 = parse_mhr(frame)
                rssi_log.write("%.3f,%s,%d,%d\n" % (now, m0[2] if m0 and m0[2] else "", m0[0] if m0 else -1, rssi))
            m = parse_mhr(frame)
            if m:
                key = (m[1], m[2], m[0])
                c, r = stats.get(key, (0, 0))
                stats[key] = (c + 1, r + rssi)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-d", "--device", required=True)
    ap.add_argument("-b", "--baud", type=int, default=250000)
    ap.add_argument("-c", "--channel", type=int)
    ap.add_argument("--scan", action="store_true", help="hop over channels 11..26")
    ap.add_argument("--channels", default="11-26", help="range for --scan, e.g. 15-20")
    ap.add_argument("-t", "--time", type=int, default=60, help="seconds per channel")
    ap.add_argument("-o", "--out", required=True, help="pcap file (or prefix with --scan)")
    ap.add_argument("--nofcs", action="store_true")
    ap.add_argument("--reset", action="store_true", help="pulse DTR/RTS at open (board with RTS wired, e.g. after flashing)")
    a = ap.parse_args()
    link = LINKTYPE_NOFCS if a.nofcs else LINKTYPE_FCS

    s = Sniffer(a.device, a.baud, boot_wait=6.0 if a.reset else 0.0, reset=a.reset)
    if a.scan:
        lo, hi = (int(x) for x in a.channels.split("-"))
        chans = range(lo, hi + 1)
    else:
        chans = [a.channel]
    for ch in chans:
        got = s.set_channel(ch)
        name = "%s_ch%d.pcap" % (a.out, ch) if a.scan else a.out
        stats = {}
        with open(name, "wb") as f, open(name + ".rssi.csv", "w") as rl:
            f.write(pcap_header(link))
            rl.write("t,src,type,rssi\n")
            n = capture(s, a.time, f, link, stats, rl)
        print("channel %d: %d frames -> %s" % (got, n, name), flush=True)
        for (pan, src, ft), (c, r) in sorted(stats.items(), key=lambda kv: -kv[1][0]):
            print("   pan=%s src=%s type=%d  n=%d  rssi_avg=%.0f" %
                  ("%04x" % pan if pan is not None else "-", src, ft, c, r / c))


if __name__ == "__main__":
    main()
