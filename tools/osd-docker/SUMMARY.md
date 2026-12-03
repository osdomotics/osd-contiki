# ten-years-after: summary

Branch `ten-years-after` of osd-contiki (merkurboard, atmega256rfr2, RPL/6LoWPAN). Goal: make the mesh stable
and the nodes maintainable. The measurements and all numbers are in `FINDINGS.md`; this page is the overview.

## 1. Build and flash environment

- All images are built in a container (Debian stretch, gcc-avr 4.9.2, avr-libc 1.8.0, the toolchain of the bootloader):
  `tools/osd-docker/Dockerfile`, image `osd-contiki-build` (`tools/osd-docker/oc.sh image`).
- `tools/osd-docker/dmake` runs `make` of the current example directory in the container:

      cd examples/osd/arduino-merkurboard
      ../../../tools/osd-docker/dmake clean
      ../../../tools/osd-docker/dmake arduino-example.osd-merkur-256.0-combined.hex \
          DEFINES=IEEE802154_CONF_PANID=0xbeef,CHANNEL_802_15_4=26,NODE_ROLE=2

  `clean` is needed whenever `DEFINES` change. `BOOTLOADER_PARTITION=1` and the plain `.hex` (not `-combined`) give
  the image for an over-the-air update of a node that runs partition 0 (and the other way round).
  `dmake flash [PART=0|1] [PORT=/dev/ttyUSB0] [HEX=file] [-n]` writes the built `-combined` image of the current
  example through the bootloader (`avrdude -D`, three attempts, verified); PART defaults to 0, `-n` only prints the
  command. Nothing is built by it, so build first with the `DEFINES` you want.
- The bootloader (`stk500boot_atmega256rfr2`, branch `ten-years-after`) builds reproducibly in the same container
  and can be flashed with an AVR Dragon (`bl.sh`); the result is byte-identical to the router that was read out.
- PAN id and channel are compile-time values (`PARAMETER_STORAGE 0`, EEPROM is not used). The default channel is 11;
  the productive net needs `IEEE802154_CONF_PANID=0xbeef,CHANNEL_802_15_4=26`.
- Border router link: `sudo tools/tunslip6 -B 38400 -s /dev/ttyUSB0 -v2 cdef::1/64`. Opening the border router's
  serial port resets it and clears its routes.

## 2. What was wrong with RPL and what changed

Found and fixed (details and measurements in `FINDINGS.md`, sections 2 to 11 and 14):

| finding | change |
|---|---|
| `etimer_set(CLOCK_SECOND * 3600)` overflows a 16 bit int on AVR: the border router's `auto_repair` started a global repair every 16 s | computed in `clock_time_t`: one repair per hour (verified on the air) |
| default Trickle `RPL_DIO_INTERVAL_DOUBLINGS 8`: a router that reboots while the border router is in a long Trickle gap waits up to 17.5 min for the next DIO | `RPL_CONF_DIO_INTERVAL_DOUBLINGS 4` (at most 65 s) |
| a router deleted the downward route to a leaf when the link metric to it turned bad (leaf in reset or asleep, advertising rank 65535); the route came back only with the leaf's next periodic DAO, 10+ minutes later | `rpl-dag.c`: routes to a neighbour that advertises rank 65535 (a leaf) are kept |
| first DIS only after 5 s / 60 s interval | `RPL_CONF_DIS_START_DELAY 1`, `RPL_CONF_DIS_INTERVAL 10`: first answer after a reset in about 20 s instead of 40 s |
| `UIP_CONF_MAX_ROUTES 4` in the platform default; a full table drops new DAOs without a message | default 20 (examples with their own project-conf keep their value) |

Results on the desk (border router, always-on router, sleeping leaf; 4 h runs with a board in reset every 15 min):
runs with the standard Trickle had long outages (6 of 28 outages longer than 2 min), runs with the changes none
(0 of 14 in each of the two final runs). Not adopted: the RSSI patch (no effect on osd-merkur-256: the interrupt
handler already subtracts 90), DAO-ACK (more airtime, no gain), the "rpl-fixes" patch set (no effect).
Reading the data: most "unreachable" probes to the leaf were answers 2 to 5 s late, not lost packets
(`FINDINGS.md` section 11).

## 3. Node roles

`DEFINES=NODE_ROLE=n` (platform `contiki-conf.h`): 0 leaf (duty cycled), 1 router (duty cycled), 2 router with the radio
always on. With a NODE_ROLE a sketch's `NETSTACK_MAC.off(1)` is ignored unless the role is 2. Without NODE_ROLE the
example (project-conf.h, sketch) decides as before. A unicast to a duty cycled router is sent as a strobe of
15 to 25 copies per frame; in a test with one ping per second this kept the border router busy for longer than the
ping interval (round trips of 20 s and more through the queue), with the radio always on one copy was enough (median 68 ms). A router that carries several nodes should have role 2.

## 4. Over-the-air update

- Node side (`apps/ota-update`): the existing `ota/*` resources and the new `ota/status`:

      app=arduino-merkurboard git=196afbc96e dirty=0 part=1 pan=beef ch=26 role=router rdc=on

  `app` is the example directory, `git` the commit of the tree, `dirty=1` means tracked files were modified,
  `part` the flash partition, `role` leaf/router, `rdc` cycled/on. `ota_version.c` is generated on every build.
- `tools/osd-ota/coapota.py`: Python 3 client (`aiocoap`) for `status`, `set-ok`, `upload`, `reboot`, `wait`.
- `tools/osd-ota/otagui.py`: Tk GUI. Node list from the border router's route table and each node's `ota/status`;
  per node App and role; Update builds in the container for the other partition with the configured PAN id and
  channel, uploads (64 byte blocks), reboots and checks the new status. Set OK is a separate click: until then a reset
  returns to the old software. Updates are refused if the running partition is not ok or if the node's PAN id or
  channel differ from the configuration. See `tools/osd-ota/README.md`.
- Measured: 79944 to 91538 byte images in 164 to 230 s; the node is back 14 s after the reboot.

## 5. Limits and open points

- All measurements are from a desk with one border router, one router and one or two leaves; no walls, no ceiling
  boards (old bootloader, no OTA), no measurement of battery life (DIO doubling 4, always-on router).
- Not tested: OTA through two hops, updating several selected nodes in one go, the leaf role with a sketch that
  forces routing in code.
- One upload to an always-on router stopped at block 1223 of 1250 with `OutOfSequence` (the node lost its write
  offset); not explained. The client now restarts the transfer at block 0 in that case.
- `arduino-relaybox` and `arduino-distance` do not build (their Makefiles lack the `json` app); relaybox has no OTA.
- 16 of 42 `arduino-*` examples keep the platform defaults for routes/neighbors (the others set 10/10).
