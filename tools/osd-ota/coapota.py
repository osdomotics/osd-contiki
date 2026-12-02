#!/usr/bin/env python3
"""OTA client for osd-contiki merkurboards (atmega256rfr2, two flash partitions).

Replacement for examples/osd/ota-update/ota_uploader.py: pure Python 3 with
aiocoap, no coap-client and no intelhex needed.  The node side is
apps/ota-update (resources below /ota/).

    python3 coapota.py ADDR query               # partitions, boot flags, ota/status if present
    python3 coapota.py ADDR status              # ota/status: app, git, dirty, part, pan, ch, role, rdc
    python3 coapota.py ADDR set-ok              # mark the ACTIVE partition ok + default + next
    python3 coapota.py ADDR upload FILE.hex     # image built for the OTHER partition
    python3 coapota.py ADDR reboot
    python3 coapota.py ADDR wait [--partition N]

ADDR is the IPv6 address of the node (without brackets).  Upload never
reboots and never marks the new partition ok: after "reboot" the node runs
the new image once (boot_next); a reset before "set-ok" returns to the old
partition.

Library use: Node(ctx, addr) with coroutines info(), upload(), reboot(), set_ok().
"""
import argparse
import asyncio
import sys
import time

import aiocoap
from aiocoap import Message, Code, Context
from aiocoap.optiontypes import BlockOption

BLOCK_SZX = 2                   # 64 byte blocks, must divide the 256 byte flash page
BLOCK = 1 << (BLOCK_SZX + 4)
CF_TEXT = 0
CF_OCTET = 42


class OtaError(Exception):
    pass


def read_ihex(path):
    """Intel hex -> (start address, bytes); gaps are filled with 0xff."""
    mem = {}
    base = 0
    with open(path) as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            if line[0] != ':':
                raise OtaError("%s:%d: not an Intel hex line" % (path, ln))
            raw = bytes.fromhex(line[1:])
            n, addr, typ = raw[0], (raw[1] << 8) | raw[2], raw[3]
            data = raw[4:4 + n]
            if (sum(raw) & 0xff) != 0:
                raise OtaError("%s:%d: checksum error" % (path, ln))
            if typ == 0:
                for i, b in enumerate(data):
                    mem[base + addr + i] = b
            elif typ == 1:
                break
            elif typ == 2:
                base = ((data[0] << 8) | data[1]) << 4
            elif typ == 4:
                base = ((data[0] << 8) | data[1]) << 16
    if not mem:
        raise OtaError("%s: no data" % path)
    lo, hi = min(mem), max(mem)
    return lo, bytes(mem.get(a, 0xff) for a in range(lo, hi + 1))


class Node:
    def __init__(self, ctx, addr, timeout=60):
        self.ctx = ctx
        self.addr = addr
        self.timeout = timeout

    def uri(self, path):
        return "coap://[%s]%s" % (self.addr, path)

    async def request(self, code, path, payload=b"", cf=None, block1=None, blockwise=False):
        msg = Message(code=code, uri=self.uri(path), payload=payload)
        if cf is not None:
            msg.opt.content_format = cf
        if block1 is not None:
            msg.opt.block1 = block1
        req = self.ctx.request(msg, handle_blockwise=blockwise)
        try:
            resp = await asyncio.wait_for(req.response, self.timeout)
        except asyncio.TimeoutError:
            raise OtaError("%s %s: no answer" % (code, path))
        except aiocoap.error.Error as e:
            raise OtaError("%s %s: %r" % (code, path, e))
        if not resp.code.is_successful():
            raise OtaError("%s %s: %s %s" % (code, path, resp.code,
                                             resp.payload.decode("utf8", "replace")))
        return resp

    async def get(self, path):
        r = await self.request(Code.GET, path)
        return r.payload.decode("utf8", "replace").strip()

    async def status(self):
        """ota/status as a dict (app, git, dirty, part, pan, ch, role, rdc); OtaError if the firmware has none."""
        r = await self.request(Code.GET, "/ota/status", blockwise=True)
        txt = r.payload.decode("utf8", "replace").strip()
        st = dict(kv.split("=", 1) for kv in txt.split() if "=" in kv)
        if "app" not in st:
            raise OtaError("/ota/status: unexpected reply %r" % txt)
        return st

    async def get_int(self, path):
        t = await self.get(path)
        try:
            return int(t)
        except ValueError:
            raise OtaError("%s: not an integer: %r" % (path, t))

    async def put_text(self, path, text):
        await self.request(Code.PUT, path, str(text).encode(), cf=CF_TEXT)

    async def info(self):
        i = {}
        i["active"] = await self.get_int("/ota/active_part")
        i["default"] = await self.get_int("/ota/boot_default")
        i["next"] = await self.get_int("/ota/boot_next")
        i["ok"] = [await self.get_int("/ota/part_ok?part=%d" % p) for p in (0, 1)]
        i["size"] = await self.get_int("/ota/part_size")
        i["start"] = [await self.get_int("/ota/part_start?part=%d" % p) for p in (0, 1)]
        return i

    async def set_ok(self):
        ap = await self.get_int("/ota/active_part")
        await self.put_text("/ota/part_ok?part=%d" % ap, 1)
        await self.put_text("/ota/boot_next", ap)
        await self.put_text("/ota/boot_default", ap)
        return ap

    async def reboot(self):
        await self.put_text("/ota/reboot", "OK")

    async def preflight(self, start, image):
        """Check the node accepts an image of this start address / size; returns the target partition."""
        i = await self.info()
        if not i["ok"][i["active"]]:
            raise OtaError("active partition %d is not marked ok (use set-ok)" % i["active"])
        if not (i["active"] == i["default"] == i["next"]):
            raise OtaError("active/default/next differ: %d/%d/%d" % (i["active"], i["default"], i["next"]))
        tp = 1 - i["active"]
        if start != i["start"][tp]:
            raise OtaError("image starts at 0x%x, partition %d starts at 0x%x "
                           "(built for the wrong partition?)" % (start, tp, i["start"][tp]))
        if len(image) > i["size"]:
            raise OtaError("image %d byte > partition size %d" % (len(image), i["size"]))
        return tp

    async def upload(self, image, progress=None, retries=6, restarts=2, log=None):
        """PUT /ota/update in 64 byte Block1 transfers.

        If the node answers OutOfSequence (it lost its write offset, for example after a reset)
        the whole transfer starts again from block 0, at most `restarts` times."""
        for run in range(restarts + 1):
            try:
                await self._upload_once(image, progress, retries)
                return
            except OtaError as e:
                if "OutOfSequence" not in str(e) or run == restarts:
                    raise
                if log:
                    log("node lost the upload offset (%s): restarting at block 0" % e)
                await asyncio.sleep(5)

    async def _upload_once(self, image, progress, retries):
        n = len(image)
        nblocks = (n + BLOCK - 1) // BLOCK
        for num in range(nblocks):
            chunk = image[num * BLOCK:(num + 1) * BLOCK]
            more = num < nblocks - 1
            errs = []
            for attempt in range(retries):
                try:
                    await self.request(Code.PUT, "/ota/update", chunk, cf=CF_OCTET,
                                       block1=BlockOption.BlockwiseTuple(num, more, BLOCK_SZX))
                    break
                except OtaError as e:
                    errs.append(str(e))
                    if attempt == retries - 1:
                        raise OtaError("block %d/%d failed after %d tries: %s"
                                       % (num, nblocks, retries, " | ".join(errs)))
            if progress:
                progress(num + 1, nblocks)

    async def wait_alive(self, partition=None, timeout=300):
        """Poll /ota/active_part until it answers (and equals partition if given)."""
        t0 = time.time()
        old, self.timeout = self.timeout, 8
        try:
            while time.time() - t0 < timeout:
                try:
                    ap = await self.get_int("/ota/active_part")
                    if partition is None or ap == partition:
                        return ap
                except OtaError:
                    pass
                await asyncio.sleep(3)
        finally:
            self.timeout = old
        raise OtaError("no answer from the expected partition within %d s" % timeout)


def _progress(done, total):
    if done == total or done % max(1, total // 20) == 0:
        print("  upload %3d %%  (%d/%d blocks)" % (100 * done // total, done, total), flush=True)


async def amain(args):
    ctx = await Context.create_client_context()
    node = Node(ctx, args.addr)
    if args.cmd == "query":
        i = await node.info()
        print("active_part  = %d" % i["active"])
        print("boot_default = %d" % i["default"])
        print("boot_next    = %d" % i["next"])
        print("part ok      = %s" % i["ok"])
        print("part_size    = %d   part_start = %s" % (i["size"], ["0x%x" % s for s in i["start"]]))
        try:
            print("status       = %s" % " ".join("%s=%s" % kv for kv in (await node.status()).items()))
        except OtaError as e:
            print("status       = (none: %s)" % e)
    elif args.cmd == "status":
        for k, v in (await node.status()).items():
            print("%-6s %s" % (k, v))
    elif args.cmd == "set-ok":
        print("partition %d marked ok, default and next" % await node.set_ok())
    elif args.cmd == "upload":
        start, image = read_ihex(args.file)
        tp = await node.preflight(start, image)
        print("image 0x%x..0x%x, %d byte, to partition %d" % (start, start + len(image) - 1, len(image), tp))
        t0 = time.time()
        await node.upload(image, _progress)
        bn = await node.get_int("/ota/boot_next")
        if bn != tp:
            raise OtaError("upload finished but boot_next is %d, expected %d" % (bn, tp))
        print("uploaded in %d s, boot_next = %d (not rebooted, not marked ok)" % (time.time() - t0, bn))
    elif args.cmd == "reboot":
        await node.reboot()
        print("reboot requested (the node restarts in about 4 s)")
    elif args.cmd == "wait":
        print("active_part = %d" % await node.wait_alive(args.partition, args.timeout))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("addr")
    ap.add_argument("cmd", choices=["query", "status", "set-ok", "upload", "reboot", "wait"])
    ap.add_argument("file", nargs="?", help="hex file for upload")
    ap.add_argument("--partition", type=int, help="wait: expected active partition")
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()
    if args.cmd == "upload" and not args.file:
        ap.error("upload needs a hex file")
    try:
        asyncio.run(amain(args))
    except OtaError as e:
        print("error: %s" % e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
