# osd-ota: see and update the software of merkurboards over the air

| file | purpose |
|---|---|
| `otagui.py` | Tk GUI: node list, build, upload, reboot, set ok, settings |
| `coapota.py` | CLI and library: `query`, `status`, `set-ok`, `upload FILE.hex`, `reboot`, `wait` |
| `otaflow.py` | update / reboot / set-ok flows used by the GUI |
| `otacfg.py` | configuration file, border router route list, container build |

## Requirements

- Python 3 with `tkinter` and `aiocoap` (`pip install aiocoap`)
- docker with the image of `tools/osd-docker` (`tools/osd-docker/oc.sh image`); images are built with `tools/osd-docker/dmake`
- an IPv6 route to the border router, e.g. `sudo tools/tunslip6 -B 38400 -s /dev/ttyUSB0 -v2 cdef::1/64`.
  Do not open the border router's serial port with anything else: that resets it and clears its routes.
- nodes whose firmware contains the `ota-update` app (`OTA_ACTIVATE_RESOURCES()`); the software status needs a build
  that includes `ota/status`

## GUI

    python3 tools/osd-ota/otagui.py [--config FILE]

The configuration (PAN id, channel, border router address, osd-contiki directory, App and role per node) is stored in
`~/.config/osd-ota/config.json` (`OSD_OTA_CONFIG` or `--config` change that).

1. **Refresh** reads the routes of the border router (`http://[BR]/`) and `ota/status` of each node.
2. Select a node, choose the **App** (directory in `examples/osd`) and the **Role** (leaf, router duty cycled, router
   radio always on), press **Update**. The image is built in the container for the other flash partition with the PAN id
   and channel of the configuration (`DEFINES=IEEE802154_CONF_PANID=...,CHANNEL_802_15_4=...,NODE_ROLE=n`), uploaded in
   64 byte blocks, the node is rebooted and its new status is checked.
3. After the update the new partition is **not** marked ok. Until **Set OK** a reset or power cycle returns to the old
   software. An update is only accepted for a node whose running partition is marked ok.
4. The update is refused if the node reports another PAN id or channel than the configuration: the new image would
   leave the net (unless "allow PAN/channel change" is set).

Nodes the border router no longer lists but that you added (Add node...) or gave an App/role are kept in the config and
shown grey as "not in route table"; they are not contacted. **Forget node** removes them (a node that is still in the
route table stays in the list, only its stored App/role is dropped). App and role of a node are stored only when you
change them.

The build runs `dmake clean` in the example directory first, so build products of that directory are replaced.

## ota/status

    app=arduino-merkurboard git=196afbc96e dirty=0 part=1 pan=beef ch=26 role=router rdc=on

`dirty=1`: tracked files had uncommitted changes when the image was built; the git hash does not identify the software.
`role` is `leaf` or `router`, `rdc` is `cycled` (duty cycled radio) or `on` (radio always on).

## CLI

    python3 coapota.py cdef::221:2eff:ff00:c715 status
    python3 coapota.py cdef::221:2eff:ff00:c715 upload image.osd-merkur-256.1.hex   # image for the other partition
    python3 coapota.py cdef::221:2eff:ff00:c715 reboot
    python3 coapota.py cdef::221:2eff:ff00:c715 wait --partition 1
    python3 coapota.py cdef::221:2eff:ff00:c715 set-ok
