# Build + flash environment for osd-contiki / merkurboard (atmega256rfr2).
# Same toolchain as the bootloader: Debian stretch, gcc-avr 4.9.2, avr-libc 1.8.0.
FROM debian/eol:stretch

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        gcc-avr=1:4.9.2+Atmel3.5.3-1 \
        avr-libc=1:1.8.0+Atmel3.5.0-1 \
        binutils-avr make avrdude faketime git ca-certificates patch \
        gcc libc6-dev python python-serial \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /tmp
