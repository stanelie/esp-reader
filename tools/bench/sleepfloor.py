# SPDX-FileCopyrightText: 2026 stanelie <github@stanelie.com>
# SPDX-License-Identifier: GPL-3.0-or-later
# Bench script: what does light sleep actually cost on this board?
#
# Deliberately not the reader. Nothing here allocates a page buffer, loads a
# font or touches the panel, so the number that comes back is the FLOOR the
# reader is built on rather than the reader's own behaviour. That separation
# is the point: an 18 mA reader average could be a reader that never rests,
# or a floor that is simply high, and averaging the real workload cannot tell
# those apart.
#
# It alternates awake and asleep in equal blocks rather than measuring each
# separately, so both levels land on ONE trace, on one rig, with one set of
# wiring and one PPK2 range. The delta between the two shelves is then a
# difference taken under identical conditions, worth much more than two
# absolute numbers taken minutes apart.
#
#     A FLAT TRACE MEANS THIS SCRIPT IS NOT RUNNING. A running copy forces a
#     square wave onto the trace whatever the sleep does, so a steady line is
#     a statement about what is executing, not about sleep. Check the startup
#     pattern below before reading anything else into the number.
#
# Run it: copy to the Badger as code.py (KEEP A COPY of the real one), power
# from the PPK2 with USB unplugged, capture, then put code.py back.
import time

import alarm
import microcontroller
import supervisor

# Bump on every edit and check it in the first log line. CircuitPython caches
# modules, and a copy that did not take looks exactly like a result that did
# not change.
BUILD = "sleepfloor-2"

# The Badger holds its own 3V3 regulator on through ENABLE_DIO. The reader
# never touches it - it lives on whatever state boot left - but a bare script
# that replaces code.py has no such inheritance to rely on, and a board that
# powers itself off mid-measurement is indistinguishable on the trace from
# one that sleeps beautifully. Asserted defensively: harmless where the rail
# is fed from elsewhere (USB, or the PPK2 landing downstream of the latch),
# and load-bearing where it is not.
ENABLE_PIN = "GPIO10"

# Marker for a PPK2 digital channel: high while asleep, low while awake, so
# the trace labels its own shelves instead of leaving it to be inferred from
# shape. GPIO4 is free (the reader uses 11/15/17/18/19/20/21/25/26/29) and is
# brought out on the Qw/ST connector, so it takes a clip not a soldering iron.
MARKER_PIN = "GPIO4"

# Diagnostics that survive having no USB. Same trick as the ESP boards'
# uart_log() on GPIO44: the whole measurement requires the cable out, which
# is also what takes the console away, so the one channel that can report
# "I am alive and I slept 10.0s" is a wire to an FTDI. None to skip it.
UART_TX = "GPIO0"
UART_RX = "GPIO1"

GRACE_S = 15          # run-in before the first transition
BLOCK_S = 10          # per awake block and per asleep block
CYCLES = 6


def _pin(name):
    return None if name is None else getattr(microcontroller.pin, name, None)


import digitalio

# Latch first, before anything that could raise. Nothing else matters if the
# board switches itself off two lines from now.
enable = None
try:
    p = _pin(ENABLE_PIN)
    if p is not None:
        enable = digitalio.DigitalInOut(p)
        enable.direction = digitalio.Direction.OUTPUT
        enable.value = True
except Exception:
    enable = None

_uart = None
try:
    tx, rx = _pin(UART_TX), _pin(UART_RX)
    if tx is not None:
        import busio
        _uart = busio.UART(tx, rx, baudrate=115200, timeout=0.05)
except Exception:
    _uart = None


def log(msg):
    print(msg)
    if _uart is not None:
        try:
            _uart.write((msg + "\r\n").encode())
        except Exception:
            pass


marker = None
try:
    p = _pin(MARKER_PIN)
    if p is not None:
        marker = digitalio.DigitalInOut(p)
        marker.direction = digitalio.Direction.OUTPUT
        marker.value = False
except Exception as e:
    log("marker unavailable (%s); no digital channel on the trace" % e)

log("\n=== %s ===" % BUILD)
log("cpu %d Hz, usb_connected=%s, latch=%s, uart=%s"
    % (microcontroller.cpu.frequency, supervisor.runtime.usb_connected,
       "held" if enable else "NOT held", "yes" if _uart else "no"))
# usb_connected matters more than it looks: the reader refuses to light sleep
# while a host is attached, and USB survives light sleep on this port, so a
# cable left in does not merely add current - it changes which path runs.
# True here means the number that follows is not the one you want.
log("grace %ds, then %d x (%ds awake / %ds asleep)"
    % (GRACE_S, CYCLES, BLOCK_S, BLOCK_S))

# Startup pattern: three short marker pulses before the grace period, so the
# trace opens with unmistakable proof the script reached this line even if
# the UART is not wired and the console is gone.
if marker is not None:
    for _ in range(3):
        marker.value = True
        time.sleep(0.15)
        marker.value = False
        time.sleep(0.15)

t0 = time.monotonic()
while time.monotonic() - t0 < GRACE_S:
    pass

for i in range(CYCLES):
    # Awake block: a busy loop, not time.sleep(). time.sleep() parks in WFI
    # on this port too, which would measure something between the shelves and
    # flatten the very difference this script exists to show.
    if marker is not None:
        marker.value = False
    t = time.monotonic()
    while time.monotonic() - t < BLOCK_S:
        pass

    # Asleep block. One TimeAlarm and nothing else: no PinAlarm, so a floating
    # or bouncing button cannot end the block early and be misread as a high
    # floor.
    if marker is not None:
        marker.value = True
    woke = alarm.light_sleep_until_alarms(
        alarm.time.TimeAlarm(monotonic_time=time.monotonic() + BLOCK_S))
    slept = time.monotonic() - t - BLOCK_S
    # A slept figure well short of BLOCK_S means something ended the sleep
    # early, and that block's current is not a floor measurement at all.
    log("cycle %d: slept %.2fs (wake=%s)" % (i + 1, slept, woke))

if marker is not None:
    marker.value = False
log("=== done; board now idles awake ===")
while True:
    pass
