"""Configuration, node discovery (border router web page) and image build for the OTA tool."""
import asyncio
import json
import os
import re
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REPO = os.path.abspath(os.path.join(HERE, "..", ".."))

ROLES = [
    ("Leaf (duty cycled)", 0),
    ("Router (duty cycled)", 1),
    ("Router (radio always on)", 2),
]

DEFAULTS = {
    "br_address": "cdef::221:2eff:ff00:c905",   # border router, serves the route list on port 80
    "panid": "0xbeef",                          # compiled into the images, must match the net
    "channel": 26,
    "repo": DEFAULT_REPO,
    "nodes": {},                                # address -> {"app": "arduino-bme280", "role": 0}
}


def config_path():
    return os.environ.get("OSD_OTA_CONFIG") or os.path.join(
        os.path.expanduser("~"), ".config", "osd-ota", "config.json")


def load(path=None):
    path = path or config_path()
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(path) as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    return cfg


def save(cfg, path=None):
    path = path or config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def parse_panid(text):
    v = int(str(text), 0)
    if not 0 <= v <= 0xfffe:
        raise ValueError("PAN id must be 0..0xfffe")
    return v


def parse_channel(text):
    v = int(str(text), 0)
    if not 11 <= v <= 26:
        raise ValueError("channel must be 11..26")
    return v


def examples(repo):
    """Example directories that can be built for a merkurboard (arduino-*)."""
    base = os.path.join(repo, "examples", "osd")
    try:
        return sorted(d for d in os.listdir(base)
                      if d.startswith("arduino-") and os.path.exists(os.path.join(base, d, "Makefile")))
    except FileNotFoundError:
        return []


# ---------------------------------------------------------------- border router

ROUTE_RE = re.compile(r"([0-9a-fA-F:]+)/128\s+\(via\s+([0-9a-fA-F:]+)\)\s+(\d+)s")


def parse_routes(html):
    """Routes of the border router web page: [{"addr", "via", "lifetime"}] sorted by address."""
    text = re.sub(r"<[^>]+>", " ", html)
    seen = {}
    for addr, via, life in ROUTE_RE.findall(text):
        seen[addr.lower()] = {"addr": addr.lower(), "via": via.lower(), "lifetime": int(life)}
    return [seen[a] for a in sorted(seen)]


def fetch_routes(br_address, timeout=30):
    with urllib.request.urlopen("http://[%s]/" % br_address, timeout=timeout) as r:
        return parse_routes(r.read().decode("latin1"))


def short_name(addr):
    """cdef::221:2eff:ff00:c715 -> c715"""
    return addr.split(":")[-1]


# ---------------------------------------------------------------- build

class BuildError(Exception):
    pass


def example_exe(example_dir):
    with open(os.path.join(example_dir, "Makefile")) as f:
        for line in f:
            m = re.match(r"\s*(?:EXE|CONTIKI_PROJECT)\s*=\s*(\S+)", line)
            if m:
                return m.group(1)
    raise BuildError("no EXE= in %s/Makefile" % example_dir)


def read_version(example_dir):
    """(git, dirty) from the generated ota_version.c of an example directory."""
    with open(os.path.join(example_dir, "ota_version.c")) as f:
        text = f.read()
    return (re.search(r'ota_git\[\] = "([^"]*)"', text).group(1),
            int(re.search(r"ota_dirty = (\d)", text).group(1)))


async def _run(cmd, cwd, log):
    p = await asyncio.create_subprocess_exec(
        *cmd, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    tail = []
    while True:
        line = await p.stdout.readline()
        if not line:
            break
        line = line.decode("utf8", "replace").rstrip()
        tail.append(line)
        del tail[:-30]
        log(line)
    rc = await p.wait()
    if rc != 0:
        raise BuildError("%s failed (exit %d):\n%s" % (" ".join(cmd[:3]), rc, "\n".join(tail[-12:])))


async def build_image(cfg, app, partition, role, log):
    """Build the OTA image (plain .hex, not -combined) of examples/osd/<app> for a flash partition
    in the container (tools/osd-docker/dmake).  Returns (hex path, git, dirty)."""
    repo = cfg["repo"]
    example = os.path.join(repo, "examples", "osd", app)
    dmake = os.path.join(repo, "tools", "osd-docker", "dmake")
    if not os.path.exists(os.path.join(example, "Makefile")):
        raise BuildError("no Makefile in %s" % example)
    if not os.access(dmake, os.X_OK):
        raise BuildError("%s not found (see tools/osd-docker)" % dmake)
    exe = example_exe(example)
    defines = "IEEE802154_CONF_PANID=0x%04x,CHANNEL_802_15_4=%d,NODE_ROLE=%d" % (
        parse_panid(cfg["panid"]), parse_channel(cfg["channel"]), role)
    log("build %s for partition %d: %s" % (app, partition, defines))
    # a changed DEFINES is not noticed by make: always start from a clean tree
    await _run([dmake, "clean"], example, lambda s: None)
    target = "%s.osd-merkur-256.%d.hex" % (exe, partition)
    await _run([dmake, "BOOTLOADER_PARTITION=%d" % partition, target, "DEFINES=" + defines], example,
               lambda s: log(s) if s.startswith(("  LD", "avr-size", "   text", "make:", "fatal")) else None)
    git, dirty = read_version(example)
    return os.path.join(example, target), git, dirty
