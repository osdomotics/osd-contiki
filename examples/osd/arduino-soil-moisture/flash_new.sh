#!/bin/bash
../../../tools/osd-docker/dmake arduino-example.osd-merkur-256.0-combined.hex DEFINES=IEEE802154_CONF_PANID=0xbeef,CHANNEL_802_15_4=26,NODE_ROLE=0
../../../tools/osd-docker/dmake arduino-example.osd-merkur-256.1-combined.hex DEFINES=IEEE802154_CONF_PANID=0xbeef,CHANNEL_802_15_4=26,NODE_ROLE=0
../../../tools/osd-docker/dmake flash PART=0
../../../tools/osd-docker/dmake flash PART=1

echo "finished, both partition flashed with the new firmware."
