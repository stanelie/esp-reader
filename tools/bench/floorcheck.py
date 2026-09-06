# SPDX-FileCopyrightText: 2026 stanelie <github@stanelie.com>
# SPDX-License-Identifier: GPL-3.0-or-later
# How much of the sleep floor is the RP2040, and how much is the board?
#
# The question this answers: light sleep now rests at 10 mA, and the next
# lever - stopping PLL_SYS and PLL_USB so only XOSC runs - is fiddly work
# with a real trap in it (clk_rtc is fed from PLL_USB, so stopping that
# without reparenting the RTC first means a board that never wakes). Worth
# doing only if the RP2040 is actually what is drawing the 10 mA.
#
# So: put the chip in the lowest state it has - XOSC dormant, which is what
# deep sleep with no TimeAlarm does - and read the line. Everything still
# drawing then is the BOARD: the 3V3 regulator's quiescent, the e-paper
# module sitting powered, the divider, leakage. That number is the floor no
# amount of clock surgery can go below.
#
#     dormant ~= 9 mA   -> the board is the floor; stop here, the PLL work
#                          would buy a fraction of a milliamp
#     dormant ~= 1 mA    -> the ~9 mA is the RP2040's clock sources, and
#                          killing the PLLs is worth the effort
#
# Run it: copy to the Badger as code.py, power from the PPK2 with USB out,
# and read the flat line after the three marker pulses stop.
#
#     The board does not come back on its own. Waking from dormant runs
#     reset_cpu(), and a hard reset on battery drops ENABLE_DIO to its reset
#     state, which cuts the 3V3 rail - so the button press that ends the
#     measurement switches the board off rather than rebooting it. That is
#     the documented Badger behaviour, not a fault. Power-cycle to get it
#     back, and put the real code.py back afterwards.
import time

import alarm
import board
import digitalio
import microcontroller

BUILD = "floorcheck-1"

MARKER_PIN = "GPIO4"
GRACE_S = 15


def _pin(name):
    return None if name is None else getattr(microcontroller.pin, name, None)


marker = None
try:
    p = _pin(MARKER_PIN)
    if p is not None:
        marker = digitalio.DigitalInOut(p)
        marker.direction = digitalio.Direction.OUTPUT
        marker.value = False
except Exception:
    marker = None

_uart = None
try:
    import busio
    _uart = busio.UART(_pin("GPIO0"), _pin("GPIO1"), baudrate=115200, timeout=0.05)
except Exception:
    _uart = None


def log(msg):
    print(msg)
    if _uart is not None:
        try:
            _uart.write((msg + "\r\n").encode())
        except Exception:
            pass


log("\n=== %s ===" % BUILD)
log("cpu %d Hz" % microcontroller.cpu.frequency)
log("Dormant in %ds. Everything still drawing after that is the board." % GRACE_S)

# Three pulses, same as sleepfloor, so the trace has an unambiguous t=0.
if marker is not None:
    for _ in range(3):
        marker.value = True
        time.sleep(0.15)
        marker.value = False
        time.sleep(0.15)

t0 = time.monotonic()
while time.monotonic() - t0 < GRACE_S:
    pass

# Marker high for the dormant window, so the shelf is labelled like the
# other test's asleep blocks rather than being inferred from where the
# trace goes quiet.
if marker is not None:
    marker.value = True

# A PinAlarm and NOTHING else. The port picks its sleep mode by what is
# armed: with a TimeAlarm set it stays on the WFI path with the RTC running,
# which is not the floor we are after. With only a pin, it calls
# xosc_dormant() and stops the crystal - the deepest state this chip has.
log("dormant now")
time.sleep(0.2)          # let the UART drain before the clocks stop
alarm.exit_and_deep_sleep_until_alarms(
    alarm.pin.PinAlarm(pin=_pin("GPIO11"), value=True, pull=True))
