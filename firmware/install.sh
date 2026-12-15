#!/bin/bash
# Symlink both board definitions into a CircuitPython checkout, apply the
# light-sleep patch if it is missing, and report drift from upstream.
#
#   ./install.sh [/path/to/circuitpython]     (default: ~/circuitpython)
#
# The definitions live here rather than in the checkout on purpose. The E290's
# is a fork of a board that exists upstream, so editing it in place would mean
# a tracked file that `git pull` silently reverts -- taking real light sleep
# with it, without changing anything you would think to look at.
set -u

CP="${1:-$HOME/circuitpython}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BOARDS_DIR="$CP/ports/espressif/boards"
PATCH="$HERE/patches/0001-opt-in-real-light-sleep.patch"

# board dir : upstream board it was forked from ("" = wholly ours)
BOARDS="heltec_vision_master_e213:
heltec_vision_master_e290_lightsleep:heltec_vision_master_e290"

if [ ! -d "$BOARDS_DIR" ]; then
    echo "error: $BOARDS_DIR not found -- is $CP a CircuitPython checkout?" >&2
    exit 1
fi

for entry in $BOARDS; do
    board="${entry%%:*}"
    upstream="${entry#*:}"
    target="$BOARDS_DIR/$board"

    if [ -L "$target" ]; then
        current="$(readlink "$target")"
        if [ "$current" != "$HERE/boards/$board" ]; then
            ln -sfn "$HERE/boards/$board" "$target"
            echo "re-pointed: $board (was $current)"
        else
            echo "already linked: $board"
        fi
    elif [ -e "$target" ]; then
        echo "error: $target exists and is not a symlink; refusing to touch it" >&2
        continue
    else
        ln -s "$HERE/boards/$board" "$target"
        echo "linked: $board"
    fi

    # Drift: for a forked board, everything but mpconfigboard.h should still be
    # byte-identical to the board it came from. A stale copy of board.c is a
    # miserable thing to debug, so surface it here instead.
    if [ -n "$upstream" ] && [ -d "$BOARDS_DIR/$upstream" ]; then
        for f in board.c pins.c mpconfigboard.mk sdkconfig; do
            if ! diff -q "$BOARDS_DIR/$upstream/$f" "$HERE/boards/$board/$f" >/dev/null 2>&1; then
                echo "  drift: $f differs from $upstream -- re-copy it:"
                echo "      cp $BOARDS_DIR/$upstream/$f $HERE/boards/$board/$f"
            fi
        done
    fi
done

echo
if grep -q "CIRCUITPY_ESP_REAL_LIGHT_SLEEP" "$CP/ports/espressif/common-hal/alarm/__init__.c" 2>/dev/null; then
    echo "light-sleep patch: applied"
else
    echo "light-sleep patch: applying..."
    if (cd "$CP" && patch -p1 < "$PATCH"); then
        echo "light-sleep patch: applied"
    else
        echo "light-sleep patch: FAILED -- without it both boards build firmware"
        echo "  that claims real light sleep and still spins on WFI at ~43 mA." >&2
    fi
fi

# Applies on top of 0001: holds claimed outputs (the E213 front light) across
# light sleep, which otherwise turns every pad into a floating input.
HOLD_PATCH="$HERE/patches/0004-light-sleep-hold-outputs.patch"
if grep -q "_hold_output_pins" "$CP/ports/espressif/common-hal/alarm/__init__.c" 2>/dev/null; then
    echo "light-sleep output-hold patch: applied"
else
    echo "light-sleep output-hold patch: applying..."
    if (cd "$CP" && patch -p1 < "$HOLD_PATCH"); then
        echo "light-sleep output-hold patch: applied"
    else
        echo "light-sleep output-hold patch: FAILED -- outputs such as the front" >&2
        echo "  light will drop during light sleep." >&2
    fi
fi

# --- Badger 2040 / RP2040 -------------------------------------------------
# Same reasoning as above, with one difference that matters: this board is
# not tracked by the CircuitPython checkout at all. It was carried for months
# as loose untracked files in one working tree, which a `git clean -fd` would
# have deleted without asking. It lives here now, and the checkout only ever
# gets a symlink.
RP_BOARDS_DIR="$CP/ports/raspberrypi/boards"
RP_BOARD="pimoroni_badger2040_stan"
RP_PATCH="$HERE/patches/0002-rp2-real-light-sleep.patch"
ROSC_PATCH="$HERE/patches/0003-rp2-rosc-quickboot.patch"

echo
if [ ! -d "$RP_BOARDS_DIR" ]; then
    echo "raspberrypi port not present in $CP; skipping the Badger."
else
    target="$RP_BOARDS_DIR/$RP_BOARD"
    if [ -L "$target" ]; then
        current="$(readlink "$target")"
        if [ "$current" != "$HERE/boards/$RP_BOARD" ]; then
            ln -sfn "$HERE/boards/$RP_BOARD" "$target"
            echo "re-pointed: $RP_BOARD (was $current)"
        else
            echo "already linked: $RP_BOARD"
        fi
    elif [ -e "$target" ]; then
        # Very likely the original untracked copy. Do not clobber it - it may
        # be the only one in existence.
        if diff -rq "$target" "$HERE/boards/$RP_BOARD" >/dev/null 2>&1; then
            echo "note: $target is a real directory identical to ours."
            echo "      rm -rf it and re-run to switch to the symlink."
        else
            echo "error: $target exists, is not a symlink, and DIFFERS from" >&2
            echo "       $HERE/boards/$RP_BOARD -- refusing to touch it." >&2
            echo "       Diff them before deciding which one is current." >&2
        fi
    else
        ln -s "$HERE/boards/$RP_BOARD" "$target"
        echo "linked: $RP_BOARD"
    fi

    if grep -q "CIRCUITPY_RP2_REAL_LIGHT_SLEEP" \
        "$CP/ports/raspberrypi/common-hal/alarm/__init__.c" 2>/dev/null; then
        echo "rp2 light-sleep patch: applied"
    else
        echo "rp2 light-sleep patch: applying..."
        if (cd "$CP" && patch -p1 < "$RP_PATCH"); then
            echo "rp2 light-sleep patch: applied"
        else
            echo "rp2 light-sleep patch: FAILED -- the Badger will build and" >&2
            echo "  run, resting at ~16 mA instead of ~2 mA." >&2
        fi
    fi

    # This one goes inside the SDK submodule, so no amount of care in the
    # CircuitPython tree protects it: fetch-port-submodules or any submodule
    # update reverts it silently, and the result builds, boots, reports the
    # right version and is merely slower to wake.
    SDK="$CP/ports/raspberrypi/sdk"
    if grep -q "Increase ROSC frequency" \
        "$SDK/src/rp2_common/pico_crt0/crt0.S" 2>/dev/null; then
        echo "rosc quickboot patch: applied"
    elif [ -d "$SDK" ]; then
        echo "rosc quickboot patch: applying..."
        if (cd "$SDK" && patch -p1 < "$ROSC_PATCH"); then
            echo "rosc quickboot patch: applied"
        else
            echo "rosc quickboot patch: FAILED -- boots are slower, nothing" >&2
            echo "  else changes, which is why it is easy not to notice." >&2
        fi
    fi
fi

echo
echo "forked from upstream $(cat "$HERE/.upstream-base" 2>/dev/null || echo '?')"
echo "build with:"
echo "  cd $CP/ports/espressif && . ./esp-idf/export.sh"
echo "  make BOARD=heltec_vision_master_e213 -j\$(nproc)"
echo "  make BOARD=heltec_vision_master_e290_lightsleep -j\$(nproc)"
echo
echo "  # Badger: needs GCC 14+ and the build venv for cascadetoml"
echo "  cd $CP && source venv/bin/activate"
echo "  export PATH=/opt/arm-gnu-toolchain-14.2.rel1-x86_64-arm-none-eabi/bin:\$PATH"
echo "  cd ports/raspberrypi && make BOARD=$RP_BOARD -j\$(nproc)"
