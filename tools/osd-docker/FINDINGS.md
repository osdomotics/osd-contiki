# ten-years-after: Findings (merkurboard, Contiki-OS fork, RPL stability)

Branch `ten-years-after` in `osd-contiki` and `stk500boot_atmega256rfr2`.
Everything below was measured on 4 boards on a desk (see "Limits"), PAN 0x5E57,
channel 14, 2.4 GHz. Raw data: `/home/pr/work/osd/dumps/` (not in git, 125+ MB).

## 0. Setup facts

- Boards: atmega256rfr2 (deRFmega256), EUI64 `00:21:2e:ff:ff:00:<id>`.
  - `c905` border router (BR), `c918` + `c7d6` nodes, `ca12` battery sniffer
    (RX/TX only, no RTS), later: spare boards.
  - Serial adapters ttyUSB0..2 (CP2102, RTS wired to RESET), sniffer on an FTDI
    (`/dev/serial/by-path/pci-0000:7c:00.4-usb-0:1.2:1.0-port0`).
- Bootloader: built reproducibly from `stk500boot_atmega256rfr2` HEAD in
  Debian stretch (gcc-avr 4.9.2, avr-libc 1.8.0), `__DATE__` faked to
  2018-08-27: **byte-identical** to the bootloader dump of a running router.
  The EUI64 sits at flash 0x3e368 (not in EEPROM!). `bl.sh flash <last 2 bytes>`.
  `flash.sh`/`autoflash.sh` of the repo derive the EUI64 from the EEPROM
  (empty on these boards) and ran `make clean`: they destroyed a board.
  Do not use them.
- Fuses of all boards: lfuse 0xf6, hfuse 0x98, efuse 0xfe, lock 0xff.
- Apps are built in a container (`tools/osd-docker/oc.sh`, same toolchain).
  The hex files of 2020-07 could NOT be reproduced byte-exact (sizes differ
  by ~1.5 %), unlike the bootloader. gcc 5.4 (buster) gives a different binary too.
- A reset pulse (DTR/RTS) is a short pulse, not a held level: a board
  "held" for 30 s answers again after ~15 s. `chaos.py` repeats the pulse
  every 2 s so the board never leaves the bootloader (timeout ~3.6 s).
- Opening a serial port pulses DTR/RTS (= reset). The battery sniffer has
  no RTS: a reset there drops it into the bootloader. `sniff.py` therefore
  opens without pulsing (use `--reset` for boards with RTS).
- The sensniff example only works with the IPv6 stack on this platform
  (the Rime build resets 3.6 s after boot) and at 250000 baud (500000
  baud: commands are not accepted). rf_environment needed a watchdog feed.

## 1. RF environment (2026-11-22, 2 min .. 5 min per channel, sniffer)

- ch 11: ZigBee, PAN 0xb5be (NWK 2007, encrypted, coordinator 0x0000, routers
  189d f599 9f63): not ours.
- ch 26: the productive OSD net, PAN **0xbeef**, IPv6 prefix cdef, EUI
  c9db c715 c851 ca2b c7ab; BR (cb:d2) was switched off, so c9db strobed
  242 copies for ~2 s without a visible ACK (ContikiMAC strobe).
- WLAN/CCA busy % (rf_environment, avg over thresholds):
  ch 11-15: 1, ch 16-19: 20-22, ch 20: 1, ch 21/22: 4, ch 23-26: 1.
  Test channel: **14** (quiet, far from ZigBee 11 and from ch 26).
- Production PAN 0xcdef (named by the user) was not seen on any channel in
  the 2-5 min windows, 0xabcd (compiled-in default) neither.

## 2. Bugs found (code, independent of RF)

1. **`etimer_set(&et, CLOCK_SECOND * 3600)` overflows on AVR** (16-bit int,
   CLOCK_SECOND 128 -> 2048 ticks = **16 s**). The `auto_repair` process of
   `examples/osd/rpl-border-router/border-router.c` (uncommitted in master,
   preserved in WIP commit fb959c47a) called `rpl_repair_root()` every 16 s.
   Sniffer: 114 DODAG version bumps in 30 min, interval 16.00 s (p10 14.8,
   p90 17.2). Every bump resets Trickle and invalidates routes. Fix:
   `variants/no-repair.patch` (or compute the delay in `clock_time_t`).
2. **[RETRACTED 2026-11-30, see the final-run section: not true for the code of
   this tree; the radio part of rssi-fix is a no-op on osd-merkur-256.]**
   **`rf230_last_rssi` is 0..84 (ED level), not dBm.** `guess_etx_from_rssi()`
   clamps at -60 -> every link had ETX 1 -> parent choice random (c7d6 sat
   behind duty cycled c918 instead of directly at the BR).
   Fix = radio part of commit `c96feda1b` (branch fix_rssi_and_MIN_RX_POWER,
   never in master): `variants/rssi-fix.patch`.
3. Default Trickle `RPL_DIO_INTERVAL_DOUBLINGS` 8: DIO interval of the BR grows
   to 2^20 ms = 17.5 min. See section 4.

## 3. Results (30 min runs, direct neighbours; CoAP GET /test/hello success)

| run | config | c918 | c7d6 |
|---|---|---|---|
| 1 | baseline (16 s repair, no rssi fix) | 91.9 % | 100 % |
| 2 | same, other day | 39.3 % | 100 % |
| 4 | no repair | 95.3 % | 47.3 % |
| 5 | no repair + rssi fix (A) | 100 % | 100 % |
| 6 | A + DIS 10 s (C), 45 min | 100 % | 100 % |

Recovery after a single reset of c7d6 (ping, includes 3.6 s bootloader):
A (DIS 60): 6.2 16.6 31.7 31.7 s; B (+DAO-ACK): 4.6 6.5 15.1 21.1 31.9;
C (+DIS 10 s): 4.7 6.1 9.1 12.1 12.1 13.6.
DAO-ACK made the BR send 72 % of all frames (strobed ACKs) and gained nothing.

## 4. Two hop chain (BR - c918 duty cycled - c7d6), 4 h, one board taken off the
air for 120 s every 15 min (`chaos.py`), then released

Chain is forced in software: `-DHIDE_SRC_LO` drops frames of one source in
`rf230_read` (TEST ONLY, `variants/hide-src.patch`).

| run | config | answered c918 / c7d6 | recoveries > 2 min | median / max |
|---|---|---|---|---|
| 9 | A + DIS10 (D) | 87 % / 52 % | 3 of 14 | 27 s / 765 s |
| 10 | D + MAX_RANKINC 256 | 68 % / 43 % | 5 of 13 | 26 / 829 |
| 12 | D + rtimer prescaler 256 | 78 % / 44 % | 5 of 12 | 29 / 795 |
| 14 | D + **DIO_INTERVAL_DOUBLINGS 4** | 91 % / 70 % | **0 of 14** | 25 / 41 |
| 15 | same as 14 (repeat) | 95 % / 79 % | **0 of 14** | 27 / 120 |
| 16 | 14 with 4 Hz channel check | 63 % / 28 % | 3 of 14 | 42 / 882 |
| 17 | 14 with 16 (-> 18) Hz | aborted after 45 min (setup replaced, see section 7) | | |

- Without the doublings limit: 13 of 39 recoveries took 600-800 s; with it
  0 of 28 (P(0 of 14 | 33 %) = 0.3 %).
- Mechanism of the 600 s hang (sniffer, run 12): c918 restarts, hears c7d6
  (rank 1021 drifting up) before the BR, both pick each other, ranks go
  411 -> 556 -> 678 -> 765 -> 65535 (infinite) within seconds. They stay
  at 65535 until the BR's next DIO; the BR's Trickle interval had grown to
  ~10-17 min (0-1 DIOs per 10 min seen), so c918 re-joined after 9.5 min.
  With doublings 4 the BR sends ~9 DIOs per 10 min (max interval 66 s).
  Cost: ~1 s of strobing per 10 min at 8 Hz; relevant for battery nodes only.
- A single reset of one board (no 120 s outage): 8 of 8 recoveries 47-67 s,
  no hang (run 13). The hang needs the outage window.
- MAX_RANKINC 256, rtimer 256 and DAO-ACK did not help (see tables).

## 5. Not verified / limits

- Desk, 4 boards, one channel, no walls; the real ceiling boards have weak links.
- ContikiMAC at 8 Hz only (4 Hz clearly worse, 16/18 Hz: see run 17).
- ContikiMAC timing: with RTIMER_ARCH_PRESCALER 1024 (15625 Hz) CCA_CHECK_TIME is
  1 tick = 64 us (nominal 122 us); prescaler 256 would give 112 us. No measurable
  effect in run 12; the effect of a 64 us CCA on missed packets was not isolated.
- Router with the radio always on (`variants/node-router.patch`) is built,
  not measured.
- `dio-doublings4` raises the control traffic; battery impact not measured.
- The old firmware on the ceiling boards (old bootloader, no OTA) was not
  touched.

## 6. How to reproduce

```
tools/osd-docker/oc.sh image
PATCH=variants/combined/Q.patch TAG=q PROG=er-example-server \
   tools/osd-docker/oc.sh build examples/osd/merkurboard 0 \
   'DEFINES=IEEE802154_CONF_PANID=0x5E57,CHANNEL_802_15_4=14'
tools/osd-docker/netns-br.sh /dev/ttyUSB2 -- tools/osd-docker/chaos.py --hours 4 \
   --node c918=/dev/ttyUSB0 --node c7d6=/dev/ttyUSB1 -o chaos.csv
tools/osd-docker/sniff.py -d <dev> -c 14 -t 3600 -o sniff.pcap    # no reset on open
tools/osd-docker/analyze.py chaos.csv --pcap sniff.pcap
```
`variants/combined/*.patch` are the stacked patch sets used in the runs
(A = no-repair+rssi-fix; B = A+dao-ack; C = B+dis10; D = no-repair+rssi+dis10;
Q = D+dio-doublings4; Q4/Q16 = Q+rate; M256 = Dn+maxrankinc256; R* = D+rtimer256;
`*h` add HIDE_SRC_LO; `Dn*` add diag resources).

## 7. Requirement from the user and what is still open (2026-11-24)

**The routing node (repeater, like `ca2b`) must run WITHOUT duty cycling
(radio always on).** The border router does this already
(`NETSTACK_MAC.off(1)` in border-router.c). Sleeping leaves (plant nodes)
keep ContikiMAC.

- **All two-hop runs 9..17 above had the routing node c918 DUTY CYCLED**
  (the merkurboard example does that) **and c7d6 was also a router
  (`RPL_LEAF_ONLY 0`)**. They do NOT represent the target setup. The rate
  runs (4 Hz, 16/18 Hz) also varied the wrong node. Treat sections 4 and the
  rate results as "duty cycled router" only.
- The doublings-4 effect (0 of 28 hangs) was found with a duty cycled router;
  with an always-on router the hang mechanism may not exist at all
  (it needs the router to miss the BR's DIO).  **Not yet measured.**
- Built, flashed in the last session, not yet evaluated:
  `variants/combined/QR.patch` (Q + `NETSTACK_MAC.off(1)` in the node =
  always-on router, goes on c918) and `QLh.patch` (Q + `RPL_LEAF_ONLY 1` +
  hide-src = sleeping leaf, goes on c7d6; border router = `q-br`).
  A 7 min check (`dumps/run18/`) was meant to confirm that unicasts to the
  router are no longer strobed (before: 15-25 copies/frame).
- Next steps: (1) confirm in run18 that copies/frame to c918 drop to ~1;
  (2) 4 h chaos run with this setup, with and without
  `dio-doublings4` (patch `variants/dio-doublings4.patch`), to see whether
  the doublings limit is still needed; (3) then the leaf rate (4/8/16 Hz) for
  the sleeping node only; (4) battery cost of the leaf; (5) make the winner
  the platform default instead of patches.

## 8. RFC conformance review of core/net/rpl (2026-11-24, code reading only)

RFC texts: RFC 6550/6551/6552/6719/6206/9010 (kept outside git in
`/home/pr/work/osd/rfc/`). Two read-only reviews; the items marked
**verified** were re-read by hand in the code, the rest is the reviewers'
reading (not run on hardware).

### Defaults: MRHOF
`rpl-conf.h:70` `RPL_SUPPORTED_OFS {&rpl_mrhof}`: MRHOF (RFC 6719) is the
only objective function, OF0 (`rpl-of0.c`) is not compiled in. The platform
changes it: `RPL_MRHOF_CONF_SQUARED_ETX 1` (link metric ETX^2/128, MAX_LINK_METRIC
2048 and PARENT_SWITCH_THRESHOLD 160 instead of 512/192), `RPL_CONF_WITH_MC 1`
with `RPL_DAG_MC_ETX`, `RPL_CONF_WITH_PROBING 1`, MinHopRankIncrease 128
(RFC default 256), Trickle Imin 12 / doublings 8 (RFC default 3 / 20).

### Deviations that probably matter for the observed hangs
| # | Where | RFC | Class |
|---|---|---|---|
| 1 | `rpl-dag.c:810-814` `min_rank` is reset whenever there was no preferred parent ("slight departure from RFC6550") | 6550 8.2.2.4 | MUST violation, **verified** |
| 2 | `best_parent` (`rpl-dag.c:854-896`) has no "candidate rank < own rank" filter; after `nullify_parents` the stale ranks of former children stay | 6550 8.2.1, 8.2.2.4 | weakness (needs #1) |
| 3 | `rpl_process_parent_event` (`rpl-dag.c:1384-1395`): after a poisoned preferred parent `nullify_parent` makes `p != preferred_parent` true on the next check, so no `rpl_select_dag`, no local repair, no trickle reset | 6550 8.2.2.5-7 | SHOULD, reading |
| 4 | A joined node at INFINITE_RANK sends **no DIS**: `rpl-timers.c:100` sends DIS only if `rpl_get_any_dag()==NULL`, but local repair keeps `joined=1` (`rpl-dag.c:1042`) | 6550 8.2.2.6 optional | not implemented, **verified**; consistent with "stays at infinity until the BR's next DIO" |
| 5 | An own rank change without parent change does not reset trickle (`rpl-dag.c:846`) | 6550 8.3 | SHOULD, **verified** |
| 6 | Neighbours heard only via multicast DIO become STALE after REACHABLE_TIME (10 min) and are excluded from `best_parent` (`rpl-dag.c:~880`) | allowed by 8.2.1 (6) | **inference**: a rarely-sending node ages out of the parent role |
| 7 | `link-stats` allocates a nbr-table entry per heard frame, table has 20 entries, with the RPL policy no LRU fallback (`link-stats.c:197-203`, `nbr-table.c:211-222`) | n/a | **inference**: slow discovery with many neighbours |

Mechanism inferred from #1+#2+#3+#4 (matches the measured ranks
411->556->678->765->65535): after a reset one router picks the other (a former
child), the cap L+MaxRankIncrease is re-armed on every detach, ranks climb and
the node ends at infinity without DIS and without trickle reset; only the next
DIO of the BR (Imax up to 17.5 min, hence the 600 s hangs) rescues it. This
also explains why `dio-doublings4` helped (shorter BR DIO interval) and why
`dis10` did not remove the hang (it only fires with no joined DAG).
**Not yet tested on hardware.**

### Interoperability suspects (INFERENCE about the peer, code facts)
- Contiki sends an ETX metric container; RFC 6719 3.4/3.5 says MUST NOT.
- Squared ETX makes advertised ranks incomparable with a standard MRHOF peer.
- MRHOF only: a root announcing OF0 (e.g. a peer that defaults to OF0) is
  dropped (`rpl-dag.c:1094-1100`); other MOP or an unknown MC type: DIO ignored.
- SenderRank in the RPL hop-by-hop option is the full Rank, RFC says DAGRank
  (`rpl-ext-header.c:127,142,499,575`): a peer sending DAGRank looks "closer"
  on every upward packet -> false loop, R bit, drops, trickle resets.
- Lollipop compare (`rpl-dag.c:263-274`) deviates from RFC 6550 7.2.
- Imin/Imax from the network are not validated (`1UL<<(imin+doublings)` UB >= 32).
Which peer the old failed interop attempt used is unknown; no traces of it
in the repos (candidates in `github/`: contiki-ng 2018-03, foren6, `tsch`,
`osd-contiki_tsch_try`, `test_dao_*.pcap` 2017-10).

### Ideas to test (not applied)
a) remove the `last_parent==NULL` min_rank reset; b) send DIS / reset trickle
when `dag->rank==INFINITE_RANK`; c) reset trickle on any own rank change;
d) SenderRank as DAGRank, `RPL_CONF_WITH_MC 0` for interop.

## 9. Always-on router runs (N series; BR + c918 radio always on, c7d6 sleeping leaf)

Setup: BR `q-br`, c918 = `variants/combined/QR.patch` (Q + `NETSTACK_MAC.off(1)`),
c7d6 = `QLh.patch` (Q + `RPL_LEAF_ONLY 1` + hide-src, ContikiMAC 8 Hz).
4 h, every 900 s one of the two boards is held in reset for 120 s (chaos.py).
Check run (7 min, no outages): unicasts to c918 are no longer strobed
(1.0 copies/frame, before 15-25), c918 CoAP 100 % / 50 ms median.

| run | config | answered c918 / c7d6 | outside own outage | recoveries > 2 min | median / max |
|---|---|---|---|---|---|
| N1 | Q (doublings 4), router always on, leaf sleeping 8 Hz | 94 % / 81 % | 99.9 % / 87.8 % | **0 of 14** | c918 21 / 26 s, c7d6 20 / 83 s |
| N2 | D (standard Trickle, doublings 8), router always on, leaf sleeping 8 Hz | 92 % / 71 % | 99.8 % / 76.4 % | **1 of 14** (319 s, c7d6) | c918 14 / 26 s, c7d6 27 / 319 s |
| N5 | D + `rpl-fixes.patch` (min_rank kept, re-select after poisoned parent, DIS at INFINITE rank) | 94 % / 63 % | 99.2 % / 72.9 % | **2 of 13** (c7d6: 239 s, 812 s) | c918 15 / 22 s, c7d6 38 / 812 s |
| N6 | N5 + dbg-state (UART state line), router always on, leaf 8 Hz | 93 % / 61 % | 99.8 % / 67.5 % | 1 of 14 (c7d6: 644 s) | c918 16 / 26 s, c7d6 23 / 644 s |

- N1 (`dumps/run19`): no hang >120 s in 14 recoveries (7 per node).
  c7d6 is only 96 % answered when both outages are excluded (leaf behind two hops
  with a 120 s router outage counted against it).
- Not yet known whether the doublings limit is still needed with an always-on
  router: N2 (same without it) decides.
- Sniffer after 4 h: 81.6 k frames, BR and c918 ~35 k each (c918 as always-on
  router sends as often as the BR), c7d6 5.5 k.

### N2 (dumps/run20): standard Trickle with an always-on router
- 1 of 14 recoveries > 2 min (c7d6, 13:01:26 -> 13:08:46 = 319 s; sniffer
  covers it). N1 (doublings 4) had 0 of 14; 0/14 vs 1/14 cannot separate the
  two configs statistically. Compared with the duty-cycled router runs
  (13 of 39 hangs of 600-800 s without doublings, 0 of 28 with) the hang
  rate is lower with the always-on router (1 of 14), but the hang is not
  gone. The remaining hang is shorter (319 s, not 600+ s).
- Hang timeline (deduplicated sniffer, RPL messages only; observed): c7d6
  is back at 13:03:36 and sends DIS (13:03:36, 13:03:46); c918 answers with
  DIOs (rank 256); c7d6 sends a DAO to c918 at 13:04:02, i.e. it had a
  parent. **NOTE: the DIOs with rank 65535 that c7d6 sends are NORMAL.**
  c7d6 is built `RPL_LEAF_ONLY 1`, and a leaf always advertises
  INFINITE_RANK in its DIOs (`rpl-icmp6.c:496-498`). They say nothing about
  c7d6 having lost its parent (an earlier version of this note read them as
  "c7d6 went to infinite rank"; that was wrong).
  At 13:08:15 c918 sends a multicast DIS, c905 answers at once (DIO rank
  128, 13:08:18), c918 re-attaches (DAO to c905 at 13:08:22/26) and c7d6 is
  reachable again at 13:08:46.
- Observed in the same run: BR (c905) DIO gaps with standard Trickle
  were 60-770 s (29 gaps > 60 s in 2.5 h, 6 of them > 400 s, one of 770 s
  starting at 12:43:34 and 714 s at 12:56:24).
- What this does and does not show: c918 sent a DIS at 13:08:15 and was
  re-attached to c905 right after; c7d6 answered again about 30 s later.
  The data does not show c7d6's own state (no log from the leaf) and does
  not prove that c918 had lost its parent before 13:08:15. Section 8's
  reading (#3-#5) is only a candidate explanation.
- Sniffer note: `sniff.py` crashed at 13:23 on a truncated frame
  (`parse_mhr` IndexError, now returns None). N2 has no pcap after 13:23;
  the chaos log is complete.

### N5 (dumps/run21): RPL fixes 1-3 from section 8 do NOT remove the hang
- 2 of 13 recoveries > 2 min, both c7d6 (239 s at 15:08, 812 s at 17:24; a
  third silence of 1154 s at 15:25 -> 15:44 is the same kind). c918 recovered
  6 of 6 within 22 s. N5 is not better than N2 (1 of 14) and N1 (0 of 14);
  with the numbers so far it looks worse for c7d6, but 2/13 vs 1/14 is not
  significant either. **The patch is therefore not a fix; the section 8
  hypothesis (#1/#3/#4 as the hang mechanism) is NOT confirmed.**
- Sniffer in the 1154 s window (15:27-15:44): c918 and c905 healthy
  (pings, DAOs c918 -> c905 continue), c918 sends 6 unicast DIOs to c7d6
  (each ~20 strobed copies), c7d6 sends no DAO between 15:27:17 and
  15:44:26 and no DIS. c7d6's own state is not visible from the air.
- Next: N6 = N5 + `dbg-state.patch` (RPL state line every 10 s on the UART) with
  `chaos.py --uartlog`, to see rank / preferred parent / default route of
  c7d6 and c918 during a hang.

### N6 (dumps/run22): the 644 s hang seen from both UARTs and the air
Release of c7d6 at 22:19:43, first ping answered 22:30:27. Observed:
- **c7d6 was fine the whole time**: its state line says `rank=384 min=384
  joined=1 defrt=1 pp=18 nbrs: 18/256/128` in every sample from 22:19:59
  to 22:30:46 (rank 384 via c918, preferred parent c918, default route set).
  On the air it sends DIS (22:19:52), a DAO to c918 (22:19:59) and again at
  22:30:17. Same sequence as in a normal recovery (21:28:48 DIS, 21:28:55
  DAO, 21:28:57 first ping answered).
- **c918 was fine too**: `rank=256 min=256 joined=1 defrt=1 pp=05`, it
  forwards the DAO to c905 (22:19:59, 22:20:11, 22:20:27, ...).
- c918's link metric to c7d6 (`d6/65535/<m>` in its table; the leaf
  advertises INFINITE rank, as a leaf does) was **3580 at the release and
  decayed with each sample (2145 at 22:24, 1822 at 22:25, 1437 at
  22:26, 1146 at 22:28:44, 924, 755, 625 at 22:30:44)**. In the normal
  recoveries it was also high at release (2592, 2547, 3633, 4608, 2728) and
  the leaf came back after 18-25 s, so the metric alone is not the
  discriminator.
- **Probes vs. air (corrects an earlier version of this note):** the prober
  sent 44 pings to c7d6 in the window 22:19:40-22:30:40, one answered.
  Only **4** echo requests for c7d6 ever appeared on the air (c905 -> c918
  at 22:20:12, :27, :42, :57; seq 33-39), c918 did **not** forward any of them to
  c7d6, and then **none** left c905 until 22:30:27 (seq 79), 10 s after
  c7d6's DAO of 22:30:17, after which c918 forwarded it at once and c7d6
  answered. So ~40 of 44 probes were dropped **before the air**, at the
  border router (or in tunslip6/the netns), and the 4 that got out were
  not forwarded by c918 either. No NS/NA appeared on the air in the hang or
  in a normal recovery.
- Reading (INFERENCE, not verified): both c905 and c918 lacked a usable
  route to c7d6 for most of the hang: c7d6's DAO of 22:19:59 was seen on
  the air, but no further DAO came until 22:30:17 (leaf sends DAOs rarely
  once it has joined). The route entry at c905/c918 may have been removed or
  never installed (candidates: no-path handling, nexthop NBR state,
  `uip_ds6_route_rm` after a dead nexthop in `tcpip.c:620-644`, or a DAO
  that was rejected). **The route tables were not printed**, so which node
  lost the route and why is open.
- The hang is therefore NOT a leaf-side RPL state problem (c7d6 had
  rank 384, parent c918, default route throughout) and not a rank/DIS
  problem. It looks like missing downward route (DAO) state at the router
  and/or the border router.
- **Next build:** extend `dbg-state` with the route table (every route:
  prefix, nexthop, lifetime) on c918, and on the BR print `uip_ds6_route_lookup`
  for c7d6 and c918 every 10 s; capture the BR UART as well
  (`--node c905=/dev/ttyUSB2` is not possible with `chaos.py` because it
  resets nodes; add a read-only `--watch` option).
- UART note: c7d6's UART output has corrupted characters (`ra??k`, `??=237`)
  in about 70 % of the lines (the sleeping leaf's USART timing); lines are
  still readable. c918's are clean.
- The N5 fixes (min_rank / re-select / DIS at INFINITE) play no role in this
  hang, since neither node is at INFINITE rank in it.

### Correction: "back" under-counts the hangs; orphan time (`orphan.py`, 2026-11-26)
`chaos.py`'s `back` is the first answered ping after a release. A leaf that
answers once and then drops out again (the N6 pattern) counted as recovered,
so the "hangs > 2 min" columns above under-count. `orphan.py` counts probe
rounds in which the router answered but the leaf did not, outside the reset
windows (+ 90 s grace):

| run | config | leaf unreachable while router answers | runs >= 120 s |
|---|---|---|---|
| N1 | Q (doublings 4) | 28/756 = 3.7 % | 1 (150 s) |
| N2 | D (standard Trickle) | 120/753 = 15.9 % | 3 (510, 585, 195 s) |
| N5 | D + rpl-fixes | 188/751 = 25.0 % | 4 (135, 795, 375, 705 s) |
| N6 | D + rpl-fixes + dbg-state | 220/752 = 29.3 % | 5 (750, 390, 630, 705, 540 s) |

- On this measure N1 (doublings 4) is clearly better than N2 (3.7 % vs
  15.9 %; 1 vs 3 long runs). The earlier reading "doublings may no longer be
  needed with an always-on router" is **not supported**; the earlier "1 of 14"
  for N2 and "0 of 14" for N1 were under-counts. One run per config, so
  this is still a single sample per arm.
- N5/N6 (rpl-fixes) are not better than N2; if anything worse (single runs,
  not significant). The fixes stay unproven; nothing supports adopting them.
- In N6, 4 of 5 long runs start right after a leaf (c7d6) outage, one after a
  router outage; the leaf outages at 20:01, 20:18 and 22:17-... differ in
  outcome, so it is not deterministic.
- BR `tunslip.log` of N6 (no wall clock, uptime counter calibrated to the
  first probe, +-60 s): route table snapshots every 600 s show the BR route
  to c7d6 **missing** (`None`) at 20:40, 20:50, 21:00, 21:20, 21:30, 21:40 and
  present (lifetime ~1700 s) again at 21:10, 21:50; "no route ... dst=c7d6"
  messages at the BR (slip-bridge) fall in the orphan runs (28-52 per
  run, 0 outside). So during an orphan run the **border router has no route to
  the leaf** and drops the probes itself.
- On the air in the orphan run of 20:36-20:52 (observed): c918 sends
  No-Path DAOs (lifetime 0) for c7d6 to c905 every 15 s (20:36:35 ...
  20:37:27, seq 5) while c7d6 is in reset, then c7d6's DAO (lifetime 30, 20:37:50,
  forwarded by c918 with seq 6) is **followed by No-Path DAOs for c7d6 again
  at 20:37:58, :38:12, ... :38:57 (seq 6)**. The next DAO for c7d6 comes
  only at 20:51:53 (leaf re-registration, lifetime unit 60 s x 30 =
  1800 s, refresh after 900-1350 s). No-Path DAOs per outage: 1-4 in the
  short recoveries, 10 in each of the five long ones (bursts of 141-161 s).
- Reading (INFERENCE): the No-Path DAOs come from `rpl-ext-header.c:508-517`
  (c918 gets a packet with the DOWN flag for c7d6 and has no route ->
  forward error -> No-Path DAO to the sender). After c7d6's new DAO they still
  arrive at c905 and mark its route NOPATH_RECEIVED (`rpl-icmp6.c:768-781`,
  route removed after `RPL_NOPATH_REMOVAL_DELAY` 60 s). The Path Sequence of
  the Transit Information option is not evaluated (`rpl-icmp6.c`
  dao_input_storing: `pathsequence` commented out), so an old No-Path can
  invalidate a newer registration (RFC 6550 9.5 / RFC 9010 require the
  sequence check). The leaf then stays unregistered until its next periodic
  DAO. **Not yet proven:** why c918 still lacks a route 8 s after having
  forwarded the DAO. N7 logs the route tables of c918 and the BR with wall
  clock to settle this.

### N7 (dumps/run23, in progress): the mechanism, seen in c918's own log
N7 = D + dbg-state on c7d6; c918 additionally prints the route table every
10 s, DAO receptions, `route-rm` and the forward-error No-Path decision; the
BR does the same with epoch stamps (`TUNLOG_TS=1`). Orphan run of 10:46-11:00
(c7d6 released 10:48:27; **all observed**, times from the c918 UART):
- 10:46:58 c918's link metric for c7d6 (`d6/65535/<m>` in its parent table)
  is 1800, 10:47:08 **2812** (> `MAX_LINK_METRIC` 2048 with squared ETX), 3850 at
  10:48:18, 2954 at 10:48:58, 2286 at 10:49:58, back under 2048 at 10:52:08.
- 10:47:07 `route-rm c7d6 life=0 fl=02` on c918: the route to the leaf is
  removed with lifetime 0, i.e. not by expiry. `routes 0:` follows.
- While the route is gone, every packet for c7d6 triggers `fwd-err nopath for
  c7d6` on c918 (10:47:20, :35, :50, 10:48:05, ...) and a No-Path DAO to c905.
- 10:48:43 c7d6 registers again (`dao-rx from c7d6 ... life=30 seq=241`,
  `route=0` before), route back at 10:48:48, **removed again at 10:48:51 with
  lifetime 0** while the metric is 2954.
- c7d6's next DAO, and with it the route, comes only at 10:59:23. The BR route
  table shows c7d6 missing from 10:48:13 to 10:59:23; `no route` for c7d6 at
  the BR for the whole time.
Code path (read, not run): `rpl_process_parent_event` (`rpl-dag.c:1375-1382`)
calls `rpl_remove_routes_by_nexthop()` (`rpl.c:211-224`, sets
`state.lifetime = 0`) when `rpl_parent_is_reachable(p)` is false, and
`rpl_parent_is_reachable` (`rpl-dag.c:214-228`) is false if the link metric
exceeds `MAX_LINK_METRIC`. c918 keeps c7d6 in its parent table (the leaf's
DIO with INFINITE rank still creates a parent entry), and the metric of that
entry is driven by c918's unacknowledged unicasts to the sleeping leaf
(`ETX_NOACK_PENALTY` 10, squared). **Reading (INFERENCE):** the router
deletes its downward route to the leaf because the leaf's *uplink-less*
neighbour entry has a bad ETX, although the leaf is not its parent; the route
returns only with the leaf's next periodic DAO (lifetime 1800 s, refresh after
900-1350 s), which matches the 10-13 min orphan runs.
Not yet shown: that every long orphan run starts this way (counted at the end
of N7), and that the N1-N2 hangs have the same cause.

Second orphan run in N7 (12:11:33 down, 12:13:35 released; observed in the same
logs): c918 metric for c7d6 128 at 12:10:06, **2547 at 12:12:06**; `route-rm
c7d6 life=0` at 12:12:07; c7d6's DAO at 12:13:50 (`route=0` before) installs the
route again; **`route-rm c7d6 life=0` again at 12:14:03**; metric under 2048 at
12:19:06; next DAO of c7d6 and the route back at 12:26:27 (first ping answered
12:26:35 = 781 s after the release). BR route table: c7d6 present until
12:13:10, absent 12:15:10-12:26:30. Same sequence as at 10:46-10:59.

### N7 final (dumps/run23, 4 h, 14 outages): the route removal is real, the 10-min hang needs a second step
orphan.py: leaf unreachable while router answers 242/756 = 32.0 %; 3 runs
>= 120 s: 10:50 (570 s), 12:15 (675 s), 13:06 (600 s).
All outages of the leaf and what c918's UART shows (`rm` = `route-rm c7d6
life=0` on c918; BR = seconds in which the BR route table lacks c7d6):

| released | first ping after | rm in window | max metric d6 at c918 | BR without route |
|---|---|---|---|---|
| 09:40 | 29 s | 2 | 3762 | 60 s |
| 09:57 | 13 s | 0 | 453 | 0 |
| 10:14 | 11 s | 1 | 2907 | 0 |
| 10:48 | 23 s | 2 | 3850 | 400 s (570 s run) |
| 11:39 | 19 s | 0 | 1682 | 0 |
| **12:13** | **781 s** | 2 | 3580 | 510 s |
| 13:04 | 27 s | 2 | 4027 | 440 s (600 s run) |
(router outages: no `rm`, max metric 192-616, always back within 25 s)

- Every leaf outage with a metric above 2048 produced a `route-rm c7d6
  life=0`; no outage below 2048 did (09:57: 453, 11:39: 1682: no rm). So the
  removal is tied to the link-metric threshold, as read in the code.
- **Not every removal gives a long hang.** Observed per leaf outage with
  `rm` (times relative to the release, c918 UART and BR table):
  - 09:40 (2 rm: -74 s, +30 s): leaf DAO seq 241 at +16 s, next DAO seq 242 at
    +123 s; BR route absent 30 s + 30 s; first ping after 29 s.
  - 10:14 (1 rm: -7 s): DAO seq 241 at +10 s (`route=0`), DAO seq 242 at
    +254 s (`route=1`: the route was already back); BR route never absent.
  - 10:48, 12:13, 13:04 (2 rm each: about -79 s and +25..28 s): DAO seq 241
    at +15..17 s, **second rm 8-13 s after that DAO**, next DAO (seq 242)
    at +657, +773, +698 s; BR route absent 570, 680, 609 s; first ping
    after 23, 781 and 27 s (the two "first ping" values of 23 and 27 s are
    answers during the 30 s window in which the route was briefly there, so
    `back` counts them as recovered; orphan.py shows the 570-675 s runs).
- Observed difference: in the three long cases the second removal happens
  after the leaf's first DAO and the route stays gone until the next DAO
  10-13 min later; in 09:40 a next DAO (seq 242) arrives after 123 s, in
  10:14 the route was not removed again. **Why the leaf's DAO arrives after
  123 s or 254 s in the short cases (and only after 11-13 min in the long
  ones) is not identified** (candidates: DAO scheduled by a DIO/DTSN
  change at the leaf, or the periodic one: lifetime 30 x 60 s, refresh at
  900-1350 s). The leaf's UART log was not examined for this.
- So the picture is: (a) a leaf outage makes c918 mark the leaf link bad
  (metric > 2048); (b) c918 deletes the route (life=0) and keeps deleting it
  as long as the metric stays above the threshold, including right after the
  leaf's new DAO re-installed it; (c) after the metric has dropped (about 4-6 min
  after the release), nothing re-installs the route until the leaf's next
  periodic DAO, 10-13 min after its boot. (a)+(b) are observed; (c) is read
  from the DAO times, the reason for the early DAO in the short cases is open.
- **Not shown / limits:** one run; only one leaf; the leaf is in reset (not
  just quiet), which is stronger than a node that sleeps; the 2048 threshold is
  specific to `RPL_MRHOF_CONF_SQUARED_ETX 1` (MAX_LINK_METRIC 2048).
  The metric is the ETX of the c918 -> c7d6 *unicasts that go unanswered
  while the leaf is in reset*; whether a leaf that merely sleeps well also
  gets this is not measured (N1-N2: no logs).

### N7: when does the leaf send its DAOs? (from the sniffer, c7d6 -> c918, offsets after the release)
| released | first ping | DAOs of the leaf (offset s, seq) |
|---|---|---|
| 09:40 | 29 s | 16/241, **123/242**, 1033/241 (restart: reset by chaos), 1138/242 |
| 09:57 | 13 s | 12/241, **117/242**, 1031/241, 1275/242 |
| 10:14 | 11 s | 10/241, **254/242**, 1077/243, 1098/244, ... |
| 10:48 | 23 s | 17/241, **657/242**, 1079/243, 1085/244, ... |
| 11:39 | 19 s | 18/241, **1048/242**, 1057/243, ... |
| 12:13 | 781 s | 15/241, **773/242**, 984/243, ... |
| 13:04 | 27 s | 16/241, **698/242**, 1045/243, ... |
- Observed: the leaf's first DAO (seq 241) comes ~10-18 s after every release,
  and the **second one (seq 242) comes at very different times: 117-123 s
  (09:40, 09:57), 254 s (10:14), 657-773 s (10:48, 12:13, 13:04), 1048 s
  (11:39)**. The long orphan runs are exactly the outages where the second DAO
  is late (657, 773, 698 s) *and* the route was removed after the first one.
  In 11:39 the second DAO is also late (1048 s) but the route had not been
  removed (metric 1682, rm 0), so the leaf stayed reachable.
- That is consistent with: the leaf only registers once at boot and then
  at its periodic interval (the DAO lifetime is 30 x 60 s = 1800 s, refresh at
  900-1350 s), so a route that c918 deletes after the first DAO is not
  re-registered for 10-13 min. The early second DAOs at 117-254 s are
  not explained (they would rescue the route if it were removed; they
  happened only when it was not).
- **Fix candidates, to be tested, not applied:** (1) a router must not delete
  the downward route of a neighbour because of the link metric
  (`rpl_process_parent_event`, `rpl-dag.c:1375-1382`; routes should
  expire by lifetime or by a no-path DAO), or only when that neighbour is
  the preferred parent; (2) the leaf should send a second DAO soon after
  the first (e.g. `RPL_DAO_DELAY` / re-DAO after a DTSN change) so that a
  deleted route is re-registered within a minute or two; (3) the leaf
  could re-register with a shorter lifetime. Each needs a run.

### N8 (dumps/run24): keep-leaf-routes (router/BR do not delete a leaf's route because of its link metric)
Setup = N7 + `variants/keep-leaf-routes.patch` on c918 and the BR
(`p->rank != INFINITE_RANK` in the check at `rpl-dag.c:1375`); leaf image
unchanged; same logs, 4 h, 14 outages.
- **Observed:** `route-rm c7d6` on c918: **0** (N7: 2 per leaf outage with metric
  > 2048). The BR route table never lacked c7d6 after a leaf outage (0 s in all
  seven leaf outages; N7: 400-510 s in three). Leaf outages with max
  metric 4692 (14:20) and 2719 (15:28) recovered in 26 s and 21 s.
- Leaf first-ping after release: n = 7, median 19 s, max 26 s (N7: 29, 13,
  11, 23, 19, 781, 27 s; with orphan runs hidden in `back`).
- orphan.py: leaf unreachable while the router answers 148/721 = **20.5 %**;
  runs >= 120 s: **0** (N7: 3 runs 570-675 s, 32.0 %). The 20.5 % is mostly
  the grace-less time right after each release: with `--grace 90` the orphan
  counts the first 90 s of each reset window out already, the rest is single lost
  pings (the leaf sleeps; ~1 ping in 8 is lost: see N1 ~4 %, N2 ~16 %).
- **The fix removes the hang that N7 explained (route deleted by the metric check).**
- **A second, different long outage appeared in N8, on the router outage of
  14:37:26 (first ping 655 s).** Observed (c918 UART): c918 comes up with
  `rank=65535 joined=1 defrt=0 pp=00`, **no parent, no DIO from the BR for 10.5 min**
  (BR DIO gap 14:30:40 + 1049 s = 14:48:09), and at 14:48:09 the BR's DIO
  arrives, c918 takes rank 256 / parent 05 immediately, and 10 s later the
  leaf's DAO is accepted. Meanwhile c918 sent no DIS (the DAG is "joined"
  at rank 65535, `rpl-timers.c:100`). BR DIO gaps with standard Trickle in
  N8: 30 gaps > 90 s, the longest 1967 s (15:09), 1246 s (15:41), 1141 s
  (16:34), 1049 s (14:30), 965 s (17:08). So a router that reboots in a long
  BR Trickle gap stays detached for as long as the gap; the other router outages
  recovered within 14-26 s because they fell in short gaps.
- This is exactly the first mechanism of this document (sections 1/8: BR
  Trickle interval up to 17.5 min, DIS only when `dag == NULL`), seen again in
  the router's own log. `dio-doublings4` was the earlier mitigation and is
  NOT in N8 (N8 is D = standard Trickle).
- So after the fix two things remain, both measured: (1) the BR's Trickle gaps
  (fix: `RPL_DIO_INTERVAL_DOUBLINGS 4`, already tested as Q/N1, or a router that
  at INFINITE rank sends DIS / makes the BR reset Trickle: section 8 #5,
  `rpl-timers.c:100` with `dag->rank == INFINITE_RANK`); (2) nothing
  else was seen as a long outage in 14 outages.
- Limits: one 4 h run; two nodes; a single threshold (2048, squared ETX);
  the sample is small (7 leaf outages). The effect of keep-leaf-routes on a
  router that really loses a *child* (child gone for good) is that the route
  stays until its lifetime ends (<= 1800 s) or a No-Path DAO arrives: not
  tested, and a stale route for up to 30 min is the cost of the change.

N8 remaining leaf failures (orphan.py rounds, router answering), by run length
of consecutive 15 s probe rounds: 1 round: 87 runs (87 rounds), 2 rounds: 17
runs, 3 rounds: 7 runs, 6 rounds: 1 run; the longest are 45 s (7 runs) and
90 s (17:03). 87 of 148 failed rounds (59 %) are single lost pings. N8 has no
run > 90 s outside the router-outage case above (compare N7: 570-675 s). Failure
rate by time since the last release: <150 s 19 %, 150-300 s 23 %, > 300 s 20 %
(N1: 23/4/2 %, N2: 29/23/13 %, N7: 35/39/30 %, N8 20/23/20 %): in N8 the
fraction is flat, i.e. not driven by the release any more. Why N8's steady
ping loss (20 %) is higher than N1's (2 %) and N2's (13 %) is **not explained**:
N1 had `dio-doublings 4`, N2 and N8 not; N8 additionally has the debug output
(UART printing on c918 and the BR every 10 s costs CPU time on the
always-on router; not measured), so the absolute numbers of N7/N8 are not
comparable to N1/N2.

### N9 (dumps/run25): Q (doublings 4) + keep-leaf-routes, no debug output
Same images as N1 (BR `Qh`, router `QR`, leaf `QLh`) plus `keep-leaf-routes.patch` on
the BR and c918; leaf image identical to N1. 4 h, 14 outages (8 router, 6 leaf),
11:13-15:13 on 2026-11-27. The BR recipe was checked byte-for-byte against N1's
image (the `Qh` patch, not `Q`, carries the hide filter).
- Observed: **no orphan run >= 120 s** (0 of 752 rounds' worth; longest not above
  90 s); first ping after release: c918 median 18 s, max 29 s (n=8), c7d6
  median 18 s, max 27 s (n=6). No outage needed more than 29 s, including
  those that fell in long BR Trickle gaps (the router outage of N8 that took
  655 s was a BR-gap case; with doublings 4 the BR sends a DIO at least every
  ~66 s).
- orphan.py: leaf unreachable while router answers **126/752 = 16.8 %**.
  Answered probes: c918 92 %, c7d6 72 % (overall, incl. reset windows).
- Where the failed leaf probes fail (sniffer, probes with router ok, outside
  reset windows; "request" = ICMPv6 echo request addressed to c7d6):
  | | answered | request never left the BR | reached c918, not forwarded | forwarded by c918, leaf silent |
  |---|---|---|---|---|
  | N1 | 96.3 % | 1.9 % | 1.1 % | 0.8 % |
  | N9 | 83.5 % | 0.7 % | 0 % | **15.8 %** |
  In N9 the loss is almost entirely at the last hop: c918 forwards the request
  (strobing the sleeping leaf), the leaf does not answer. In N1 the little loss
  there was is mostly at the BR.
- **Not explained, and not attributable to one change:** N9 and N1 differ by
  `keep-leaf-routes` only, but N1 lost 3.7 % and N9 16.8 %. N1 ran once
  (night, 19:19-23:20), N9 once (day). The other runs without debug output
  or with it lie between: N2 15.9 %, N5 25.0 %, N6 29.3 %, N7 32.0 %, N8 20.5 %.
  Either `keep-leaf-routes` costs last-hop deliveries (a stale route to a
  leaf in reset keeps c918 strobing for packets that cannot be answered, and
  those probes land in the "leaf silent" class), or N1 was a lucky run. One
  run each cannot separate the two. **A repeat of N1 is the missing control.**
- What N9 does show: the long hangs of N2/N7 (>= 120 s, 3 of 14 outages each) did
  not occur in N8 and N9 (0 of 14 each).
- Summary table, orphan.py (leaf unreachable while router answers / runs >= 120 s):
  N1 3.7 % / 1 (150 s), N2 15.9 % / 3, N5 25.0 % / 4, N6 29.3 % / 5,
  N7 32.0 % / 3, N8 20.5 % / 0, N9 16.8 % / 0.

### N10 (dumps/run26): control, repeat of N1 with the same hex files (2026-11-29, 13:44-17:44)
Border router `q-br` (md5 c3996472), router `qr-c918`, leaf `ql-c7d6`: the images of N1,
byte for byte, same chaos protocol, no debug output.
- orphan.py: leaf unreachable while router answers **147/756 = 19.4 %**; runs >= 120 s: **0**.
  N1 (identical images) had 3.7 % and one 150 s run. First ping after release: c918 median
  22 s / max 26 s (n=5), c7d6 median 21 s / max 48 s (n=9).
- Where the failed probes fail (sniffer, as for N9): answered 80.6 %, forwarded by c918 but
  leaf silent 15.1 %, never left the BR 4.1 %, reached c918 but not forwarded 0.1 %.
  The N9 pattern (loss on the last hop) is the same as in N10 without the fix.
- **So N1's 3.7 % was not reproducible**: the same images gave 3.7 % and 19.4 %
  (night vs. afternoon, five days apart; N6 at night gave 29.3 %, so time of day does not
  explain it). The spread between identical runs is at least 3.7-19.4 %. With
  one run per variant, **N9 (16.8 %) cannot be told apart from N10 (19.4 %), and
  keep-leaf-routes shows no measurable cost for the delivery rate.**
  The earlier reading "keep-leaf-routes may cost last-hop deliveries" is not supported.
- Strobe length of echo requests c918 -> c7d6 (one MAC sequence number = one
  transmission, copies < 1 s apart; includes the reset windows, so only compare the runs
  with each other): answered requests need median 13 / 14 / 12 copies (N1 / N9 / N10);
  unanswered ones median 183 / 25 / 26 copies, unanswered n = 38 / 326 / 585 of 822 / 1225 /
  1524 requests (4.6 % / 27 % / 38 %). N1 stands apart from both later runs in the same
  way; the reason is not known.
  (An earlier remark that c918 "strobes 40-500 times per request" came from counting by
  echo sequence number, which is always 1 with `ping6 -c 1`; it is wrong and not used.)

### Where this leaves the long hangs (orphan.py runs >= 120 s, 14 outages per run)
| Run | Trickle | keep-leaf-routes | long runs | orphan time |
|---|---|---|---|---|
| N2 | standard | no | 3 | 15.9 % |
| N7 | standard | no (debug) | 3 | 32.0 % |
| N8 | standard | yes (debug) | 0 | 20.5 % |
| N1 | doublings 4 | no | 1 (150 s) | 3.7 % |
| N10 | doublings 4 | no | 0 | 19.4 % |
| N9 | doublings 4 | yes | 0 | 16.8 % |
- Observed: standard Trickle without the fix: 6 long runs in 28 outages; with the fix: 0 in 14
  (N8). Doublings 4 without the fix: 1 long run in 28 outages (N1, N10); with the fix: 0 in 14
  (N9). N8's remaining long outage (655 s, router) happened in a BR Trickle gap; doublings 4
  removes those gaps (BR DIO at least every ~66 s).
- **What is not shown:** whether keep-leaf-routes adds anything on top of doublings 4. The two
  Q runs without the fix had 1 + 0 long runs, the one Q run with it 0; that is not a difference
  these samples can resolve. The route removal itself was only logged in N7/N8 (standard
  Trickle); N1/N10 have no route logs, so it is open whether it also happened there.
  What the data supports: `dio-doublings 4` on the BR is the change with the clearest
  effect on the long outages; keep-leaf-routes removes the specific mechanism seen in N7 and
  costs no measurable delivery, at the price of a stale route (<= 1800 s) to a leaf that is
  really gone.
- The steady loss of ~15-20 % of the pings to the sleeping leaf (last hop) is unexplained
  and unaffected by every variant after N2; it is the largest remaining effect.

## 10. Final run on the committed sources (dumps/run27, 2026-11-30 12:10-16:10)
Sources: commit `a9f357aab` (dio-doublings 4, keep routes to leaf-only neighbours,
auto_repair overflow fixed) without any patch; only the roles come from
`node-router.patch` (c918 radio always on) and `node-leaf.patch` + `hide-src.patch`
(c7d6 leaf, hides source 05; BR built with `HIDE_SRC_LO=0xd6`). **No** `dis10`, no
`rssi-fix`, **auto_repair active** (first run with the hourly global repair). 14 outages.
- Observed: orphan.py: leaf unreachable while router answers **80/755 = 10.6 %**; runs >= 60 s: **0**.
  First ping after release: c918 median 42 s / max 56 s (n=5), c7d6 median 36 s / max 47 s (n=9).
  Answered: c918 94 %, c7d6 76 %. Two-hop chain verified (0 direct frames c905 <-> c7d6).
- Hourly repair: the BR's DODAG version went 240 -> 241 (13:11:04) -> 242 (14:11:01) ->
  243 (15:11:00) -> 244 (16:10:57), i.e. exactly once an hour (the 16 s repeat of the
  old bug is gone). The probes around the four bumps show no outage; individual lost
  pings occur at the usual rate (c7d6 3 of ~14 around 14:11). The values 13, 227 seen
  next to a version on the air (13:55:36, 15:39:32) are the leaf/router echoing old
  frames and are not new BR versions.
- Slower recovery than N9/N10: median first ping 36-42 s here vs 18-22 s in N9/N10. The
  cause is visible on the air: the first DIS after a release comes after median 28 s (c918) and
  30 s (c7d6) here vs 9-10 s in N9/N10, the first DAO after 32-36 s vs 12-16 s. The only
  relevant difference to N9/N10 is `dis10` (RPL_CONF_DIS_START_DELAY 1, RPL_CONF_DIS_INTERVAL 10),
  which is in N9/N10 and not in the final sources. **Observed: dis10 halves the time to the
  first answer after a reset; not adopted yet (not requested), the decision is the user's.**
- Summary of orphan time (leaf unreachable while router answers): final 10.6 %; N9 16.8 %, N10
  19.4 %, N1 3.7 %. Not distinguishable with one run each; no long outage in the final run.

### Correction of the earlier RSSI finding (bug 2 in section 2)
The radio part of `rssi-fix.patch` changes nothing that matters for osd-merkur-256:
- In the tree `halbb.c:644` already subtracts 90 (`rf230_last_rssi = ED - 90`) and
  `rf230_last_rssi` is `int8_t`; `link-stats` therefore gets dBm.
- `RF230_MIN_RX_POWER` is defined only inside a comment of `contiki-conf.h`
  (lines 114-125), so the hunks that use it are dead code.
- Bench test (c918 alone, 70 s each, link-stats table printed over the UART): without the
  patch `05: rssi=-50 etx=128, d6: rssi=-42 etx=128`; with it `05: -51, d6: -42`, ETX equal.
- So the earlier statement "every ETX = 1 because RSSI is 0..84, random parent choice" was
  wrong for this tree; the sentence in section 2 came from the old branch
  `fix_rssi_and_MIN_RX_POWER` and from my reading of `rf230bb.c` without checking `halbb.c`.
  The 30-min results "A" (100 %/100 %) therefore came from removing the 16 s repair,
  not from the RSSI patch. `rssi-fix` is not in the sources.

## 11. Second final run with dis10 (dumps/run28, 2026-11-30 23:24 - 2026-12-01 03:24)
Sources: commit `ff5a51071` (= `a9f357aab` + `RPL_CONF_DIS_START_DELAY 1`, `RPL_CONF_DIS_INTERVAL 10`),
roles from `node-router` / `node-leaf` / `hide-src`, images built from the tree (no PATCH for the
RPL code). Hourly repair active: BR DODAG version 240 -> 241 -> 242 -> 243 -> 244 at 00:25, 01:25,
02:25, 03:25. 14 outages (9 router, 5 leaf).
- Observed, recovery: first answered ping after release c918 median 20 s / max 26 s (n=9), c7d6
  median 24 s / max 44 s (n=5); first run without dis10: 42 / 56 s and 36 / 47 s. The released
  router's first DIS comes after 8-9 s (28 s without dis10), its first DAO after 12-17 s. The
  leaf sends a DIS only if it has not heard a DIO first (in the first three leaf outages it sent
  none and registered with a DAO after 8-11 s; later ones DIS at ~10 s, DAO at 16-21 s).
  **So dis10 halves the time to the first answer, as in N9/N10.**
- orphan.py: 143/750 = **19.1 %**, one run >= 120 s (03:07:00, 270 s), one of 60 s. See below:
  that run is not a routing hang.

### Correction: most "failed probes" to the leaf are late replies, not lost ones
chaos.py waits 2 s per probe (`ping6 -c 1 -W 2`). Matching each failed probe to the leaf's echo
replies on the air (first reply within 30 s after the probe; the matching can attach a late
reply of the previous probe to the next one, so the 5-30 s class is uncertain):
| run | answered <= 2 s | reply 2-5 s late | reply 5-30 s late | no reply within 30 s |
|---|---|---|---|---|
| N1 | 96.3 % | 0.7 % | 1.5 % | 1.6 % |
| N10 | 80.6 % | 16.6 % | 2.1 % | 0.7 % |
| final (dis10 off) | 89.4 % | 9.9 % | 0.7 % | 0 % |
| final2 (dis10 on) | 80.9 % | 15.3 % | 3.7 % | 0 % |
- Observed: in N10, final and final2 almost all "unreachable" rounds had a reply on the air a few
  seconds later; truly unanswered probes are 0-0.7 %. N1 is the exception: its failures are real
  (no reply in 1.6 %) and there are few late replies (0.7 %).
- The echo-request latency c918 -> leaf -> reply (all requests outside the reset windows) is
  median 0.2 s in all runs but the tail differs: p90 2.6 s (final), 4.2 s (final2), 3.0 s (N10);
  replies later than 5 s: 3.3 % (final), 8.3 % (final2), 3.7 % (N10).
- The 270 s "run" at 03:07 in final2: the BR, c918 and the leaf were all registered (DAO of the leaf
  at 03:07:13 reaches the BR), c918 forwarded every request and c7d6 answered each one after
  4-10 s (03:07:07, :21, :37, :58, 03:08:10, :23, :39, ...). **It is a stretch of slow replies,
  not a missing route.** The leaf sent many DAOs in that period (about every 1-2 minutes
  from 03:03 to 03:11); why is not explained.
- Consequence for all earlier statements: orphan.py and the "answered" percentages for the leaf
  count a reply later than 2 s as lost. This does **not** change the long hangs of N2/N7 that were
  confirmed with the route tables (N7: BR without route, `no route` at the BR, DAO and No-Path
  frames), but the steady "15-20 % loss on the last hop" and the N1-vs-N10 difference are mostly a
  latency effect (more replies in the 2-5 s class), not packet loss. Why the same images were
  fast in N1 (night, 24 Nov) and slow in N10/final2 is **not explained**; radio environment
  (the 2.4 GHz band on the desk was not measured during the runs) is a candidate, nothing more.
- For the application (CoAP with a few seconds of timeout, sleeping sensor nodes) a 2-5 s tail is
  probably acceptable; a CoAP client with the default ACK timeout of 2-3 s and 4 retransmissions
  still gets an answer. Not tested with real CoAP requests in these runs.

### Summary of the final state
| item | state |
|---|---|
| `auto_repair` overflow | fixed, hourly repair verified on the air (versions +1 per hour) |
| `RPL_CONF_DIO_INTERVAL_DOUBLINGS 4` | adopted |
| leaf routes kept at routers | adopted (`rpl-dag.c`) |
| `dis10` | adopted |
| `rssi-fix` radio patch | not adopted (no-op on osd-merkur-256, see section 10) |
| `rpl-fixes` (min_rank, DIS at INFINITE, re-select) | not adopted (no effect, N5) |
| ping prober timeout | 2 s; late replies count as lost (see above) |

## 12. Build switch ROUTER_ALWAYS_ON (2026-12-01)
- `-DROUTER_ALWAYS_ON` (e.g. `DEFINES=ROUTER_ALWAYS_ON=1`), in `platform/osd-merkur-256/contiki-conf.h`
  after the project config: sets `PARAMS_MACCONF 1` (`contiki-main.c` then calls `NETSTACK_MAC.off(1)`,
  banner "Switch Reciver always on") and forces `RPL_CONF_LEAF_ONLY 0`, which 8 `arduino-*` examples
  set to 1 in their `project-conf.h` (bme280, dallastemp, delta-peak-charger, fensteralarm,
  htu21-epaper15, led, soil-moisture, sygonix-valve). `PARAMS_MACCONF` in `params.h` is now overridable.
  No change to any example; without the define nothing changes.
- Builds checked (container, `dmake`): `arduino-merkurboard` with/without the switch,
  `arduino-bme280` with/without (the router build is 1012 bytes larger = routing code is in).
- Measured on the desk, BR `c905` (rpl-border-router from the tree), router `c918` (arduino-merkurboard),
  sniffer `c7d6` (sensniff), PAN 0x5E57 / ch 14, 170 pings BR -> router, 1/s (`dumps/sw/`):
| router | copies per unicast frame BR -> router (median / p90 / max) | pings answered | RTT median |
|---|---|---|---|
| duty cycled (no switch), run 1 | 19 / 44 / 72 | 101/170 | 25 s |
| duty cycled (no switch), run 2 | 19 / 45 / 86 | 110/170 | 21 s |
| `ROUTER_ALWAYS_ON` | **1** / 1 / 3 | **165/170** | **68 ms** |
- Observed: with the switch the router receives every unicast in a single copy (no strobing).
  The RTTs of the duty-cycled rows are queueing delay of a 1 ping/s flood, not the latency of one
  request: see section 13 (an earlier remark here blamed the sketch loop; that was wrong).
  The `Routes [4 max]` of the banner is explained in section 13.
- Not tested: battery/current of an always-on router, more than one leaf, the switch in the
  `rpl-border-router` (it is always on anyway).

## 13. Follow-up: `Routes [4 max]` and the 20 s RTT (2026-12-01)
### Routes [4 max]
- Observed: `platform/osd-merkur-256/contiki-conf.h` (ContikiMAC branch, `#elif 1`) sets
  `UIP_CONF_MAX_ROUTES 4` and `NBR_TABLE_CONF_MAX_NEIGHBORS 20`. The examples override it in
  their `project-conf.h`: 26 of 42 `arduino-*` examples set routes 10 / neighbors 10, the border router
  40 / 40; 16 examples keep 4 / 20: arduino-climate, -coaps, -delta-peak-charger, -epaper15,
  -fensteralarm, -htu21-epaper15, -i2c-scanner, -lightactor, -merkurboard, -relaybox, -rfid-rc522,
  -senml-actuator1, -servo, -settingsmanager, -soil-moisture, -sygonix-valve. (ca2b, built in 2020,
  printed 10/10: a bme280-like project-conf.)
- Read from the code, not measured: `UIP_DS6_ROUTE_REMOVE_LEAST_RECENTLY_USED` is not defined anywhere,
  so with a full table `uip_ds6_route_add` returns NULL, `dao_input` logs "Could not add a route
  after receiving a DAO" (`rpl_stats.mem_overflows`), and sends a NACK only if the DAO asked for an
  ACK (the config has `RPL_CONF_WITH_DAO_ACK` off): the node behind it silently stays without a
  downward route. The route table counts every descendant, not only direct children.
- RAM per route: 30 byte route entry + 4 byte neighbor-route entry, about 34 byte; 16 more routes cost
  about 550 byte (the merkurboard router image had > 18 KB stack/heap reserve).
- Decision for the user: a router that carries several sensors (lightactor, relaybox, servo, ...)
  needs more than 4; the platform default could be raised, the examples that set 10 keep 10.
### 20 s RTT of the duty-cycled router
- Not the MCU sleep: `arduino-merkurboard/project-conf.h` sets `RDC_CONF_MCU_SLEEP 0`, so
  `mcu_sleep_set(128)` in the sketch has no effect on ContikiMAC. Builds with `mcu_sleep_set(16)` /
  `(0)` changed the RTT from 25 s to 12 s / 15 s only (1 ping/s, 170 pings, one run each).
- Observed, on the air (`dumps/sw/`): the delay is in the border router before the first copy of a
  request is sent (first copy lags the nominal 1 s ping spacing by median 14-20 s); request ->
  reply on the air is 1.0-1.5 s. A unicast to a sleeping neighbour occupies the BR for more than
  the ping interval (strobe, retry bursts), so 1 ping/s is a saturation test.
- Same flood against `er-example-server` (merkurboard, duty cycled): RTT median 4 s, 17 % lost; against
  arduino-merkurboard: median 25 s, 35-40 % lost. The sketch variant is slower under flood
  (median 2 strobe bursts per request vs 1); the cause of that difference is not isolated.
- Without saturation (60 pings, 5 s apart) both answer 60/60: er-example-server median 262 ms /
  p90 1.8 s / max 3.4 s, arduino-merkurboard median 190 ms / p90 1.3 s / max 2.2 s.
  ROUTER_ALWAYS_ON at 1 ping/s: 165/170, median 68 ms.
- One anomalous run (er-example-server, 5 s spacing, started right after another run without
  reflash): 0/60 answered, 4186 copies of echo replies from the BR to c918 on the air, looks like a
  reply loop BR <-> router; not reproduced in the repeat, not explained.

## 14. NODE_ROLE and ota/status (2026-12-02)
- `-DROUTER_ALWAYS_ON` (section 12) is replaced by `DEFINES=NODE_ROLE=n` in
  `platform/osd-merkur-256/contiki-conf.h`: 0 leaf (RPL leaf only, duty cycled), 1 router (duty
  cycled), 2 always-on router. With a NODE_ROLE a sketch's `NETSTACK_MAC.off(1)` is ignored unless the
  role is 2 (`turn_off()` in `contikimac.c`), so the role is what was built. Without NODE_ROLE the
  example decides as before (project-conf.h, sketch). `contikimac_radio_always_on()` reports the
  runtime state.
- New resource `ota/status` (`apps/ota-update/res_status.c`), registered by `OTA_ACTIVATE_RESOURCES()`,
  Block2 (about 85 byte): `app=arduino-merkurboard git=e8735f4fcd dirty=0 part=0 pan=beef ch=26 role=router rdc=on`.
  app/git/dirty come from `ota_version.c`, generated by a make rule in `Makefile.ota-update` on every
  make (only touched when the content changes; gitignored). Without .git: `git=unknown dirty=1`;
  `OTA_APP`/`OTA_GIT`/`OTA_DIRTY` can be given to make.
- Measured on c918 (flashed through the bootloader, status read over the air from the host through
  the border router, PAN beef / ch 26):
| image | status |
|---|---|
| arduino-merkurboard NODE_ROLE=0 | role=leaf rdc=cycled |
| arduino-merkurboard NODE_ROLE=1 | role=router rdc=cycled |
| arduino-merkurboard NODE_ROLE=2 | role=router rdc=on |
| arduino-lightactor (sketch calls off(1)) NODE_ROLE=1 | role=router rdc=cycled (call ignored) |
| arduino-lightactor, no NODE_ROLE | role=router rdc=on (sketch decides) |
- Not tested: `role=leaf` with a sketch that forces a router in code other than LEAF_ONLY; the
  status of a node reached through two hops.
- `arduino-relaybox` and `arduino-distance` do not build (also without these changes): their
  Makefiles lack the `json` app that `../resources-common/res-rpl.c` needs; relaybox has no
  `ota-update` app either.

## 15. OTA tool (2026-12-02)
- `tools/osd-ota/` (see its README): `coapota.py` client, `otagui.py` Tk GUI. Measured: OTA of arduino-bme280
  (91538 byte) to c715 in 230 s, of arduino-merkurboard (79944 byte) to c918 in 164 s (64 byte blocks, a leaf
  and an always-on router). Reboot into the new partition 14 s. A second reboot without Set OK
  returned c918 to the old partition (checked).
- Observed once, not explained: during a GUI update of c918 the node answered `4.13 OutOfSequence` from
  block 1223 of 1250 on (6 tries); the same upload ran through at the next attempt. An answer
  OutOfSequence means the node's write offset is below the block sent (a reset of the node would do
  that). The client now restarts the transfer at block 0 on OutOfSequence (twice at most).
- GUI checks run (virtual display, real nodes): list from the border router, refusal for a partition not
  marked ok, refusal for a PAN id different from the node's, Set OK, Update with build/upload/reboot/status
  check, Reboot, settings dialog (input validation, saved file), Add node. Not run: the Update button of
  several selected nodes at once; a node with two hops to the border router.
