# Power bench scripts

Two throwaway `code.py` files that measure what the reader's own average
cannot separate. Both are for the Badger 2040; both print a build stamp and
mirror it to a UART, because the measurement requires USB unplugged and that
is exactly what takes the console away.

Copy one to the board as `code.py` (**keep a copy of the real one**), power
from the PPK2 with USB out, capture, then put `code.py` back.

| | measures | wake |
|---|---|---|
| `sleepfloor.py` | light sleep floor, against an awake control | TimeAlarm, per cycle |
| `floorcheck.py` | the board's own floor, chip fully dormant | **none - see below** |

## sleepfloor.py

Alternates 10 s awake and 10 s asleep so both shelves land on one trace, one
rig, one PPK2 range. The delta between two shelves taken under identical
conditions is worth much more than two absolute numbers taken minutes apart.

- Marker on GPIO4 (free; on the Qw/ST connector, so a clip not an iron):
  high while asleep, low while awake. Three short pulses at startup mark t=0.
- The awake block is a busy loop, deliberately. `time.sleep()` parks in WFI
  on this port too, and would measure something between the shelves.
- Each cycle prints `slept X.XXs`. That is the check that matters: it proves
  the wake fired *and* that the RTC is still counting at the right rate. A
  figure well off 10.00 s means an alarm-clock problem, not a power one.
- **A flat trace means the script is not running.** A running copy forces a
  square wave onto the trace whatever the sleep does.

## floorcheck.py

Puts the RP2040 in XOSC dormant, its lowest state. Whatever still draws is
the board - regulator, panel, divider - and that is the floor no clock work
can go below. Run this *before* investing in firmware changes: it is what
proved the residual was the chip and not the board, and so that stopping the
PLLs was worth writing.

**It does not wake, by design.** Waking from dormant runs `reset_cpu()`, and
a hard reset drops `ENABLE_DIO`, so the board powers off rather than
rebooting. Power-cycle to get it back. Nothing is wrong.

## What these produced

| state | stock | patched |
|---|---|---|
| awake, 125 MHz | 25 mA | 25 mA |
| light sleep | 16 mA | 2 mA |
| deep sleep | 1 mA | 3 µA |
| reader average, 1 page / 10 s | 18 mA | 5 mA |

Board floor, chip dormant: **1 mA** - which is what made the deep-sleep
power-off worth doing, and what capped how much the light-sleep work could
ever win.
