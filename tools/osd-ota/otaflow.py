"""Update, reboot and set-ok flows of the OTA tool (GUI independent).

A flow talks to the user interface through an object with three methods:
    log(text)                        one line of text
    progress(done, total, text)      done/total == None: no progress bar
    state(addr, text)                short state shown in the node list
"""
import asyncio

from coapota import Node, OtaError, read_ihex
import otacfg


async def read_node(ctx, addr, timeout=20):
    """Status and partition info of a node: {"status": dict|None, "info": dict|None, "error": str|None}."""
    node = Node(ctx, addr, timeout=timeout)
    out = {"status": None, "info": None, "error": None}
    try:
        out["info"] = await node.info()
    except OtaError as e:
        out["error"] = str(e)
        return out
    try:
        out["status"] = await node.status()
    except OtaError:
        pass                    # firmware without ota/status
    return out


def role_of(status):
    """Role number (0 leaf, 1 router, 2 always-on router) of an ota/status dict."""
    if not status:
        return None
    if status.get("role") == "router":
        return 2 if status.get("rdc") == "on" else 1
    return 0


async def update(ctx, cfg, addr, app, role, ui, force=False):
    """Check, build, upload, reboot and verify.  Leaves the new partition unmarked (Set OK is separate)."""
    node = Node(ctx, addr)
    ui.state(addr, "checking")
    ui.progress(None, None, "checking %s" % addr)
    info = await node.info()
    try:
        st = await node.status()
    except OtaError:
        st = None
    want = (otacfg.parse_panid(cfg["panid"]), otacfg.parse_channel(cfg["channel"]))
    if st is None:
        if not force:
            raise OtaError("%s has no ota/status, PAN and channel cannot be verified; "
                           "enable 'allow PAN/channel change' to continue" % addr)
    else:
        have = (int(st["pan"], 16), int(st["ch"]))
        if have != want and not force:
            raise OtaError("%s runs PAN 0x%04x channel %d but the configuration says PAN 0x%04x channel %d: "
                           "the new image would leave the network. Enable 'allow PAN/channel change' "
                           "if that is intended" % ((addr,) + have + want))
        if st["app"] != app:
            ui.log("note: %s runs %s, building %s" % (addr, st["app"], app))
    tp = 1 - info["active"]
    if not info["ok"][info["active"]]:
        raise OtaError("active partition %d of %s is not marked ok: press Set OK first" % (info["active"], addr))

    ui.state(addr, "building")
    ui.progress(None, None, "building %s for partition %d" % (app, tp))
    hexfile, git, dirty = await otacfg.build_image(cfg, app, tp, role, ui.log)
    if dirty:
        ui.log("warning: the source tree has uncommitted changes (git %s, dirty)" % git)
    start, image = read_ihex(hexfile)
    await node.preflight(start, image)
    ui.log("image %s: %d byte for partition %d, git %s%s" % (app, len(image), tp, git, " (dirty)" if dirty else ""))

    ui.state(addr, "uploading")
    await node.upload(image, lambda d, t: ui.progress(d, t, "upload %d%%" % (100 * d // t)), log=ui.log)
    bn = await node.get_int("/ota/boot_next")
    if bn != tp:
        raise OtaError("upload finished but boot_next is %d, expected %d" % (bn, tp))

    ui.state(addr, "rebooting")
    ui.progress(None, None, "rebooting")
    await node.reboot()
    await asyncio.sleep(8)
    try:
        await node.wait_alive(tp, 300)
    except OtaError:
        raise OtaError("%s did not come back from partition %d; after a power cycle it returns to "
                       "partition %d" % (addr, tp, info["active"]))
    try:
        st2 = await node.status()
    except OtaError:
        st2 = None
    if st2 is None or st2.get("git") != git[:len(st2.get("git", ""))] or st2.get("app") != app:
        ui.log("warning: after the reboot the node reports %s" % (st2 or "no status"))
    else:
        ui.log("%s now runs %s" % (addr, " ".join("%s=%s" % kv for kv in st2.items())))
    ui.progress(None, None, "")
    ui.state(addr, "updated, not ok")
    return st2


async def reboot(ctx, addr, ui):
    node = Node(ctx, addr)
    ui.state(addr, "rebooting")
    await node.reboot()
    await asyncio.sleep(8)
    ap = await node.wait_alive(None, 300)
    ui.log("%s is back on partition %d" % (addr, ap))
    ui.state(addr, "rebooted")


async def set_ok(ctx, addr, ui):
    node = Node(ctx, addr)
    ap = await node.set_ok()
    ui.log("%s: partition %d marked ok (default and next)" % (addr, ap))
    ui.state(addr, "ok")
