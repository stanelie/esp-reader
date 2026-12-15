# SPDX-FileCopyrightText: 2026 stanelie <github@stanelie.com>
# SPDX-License-Identifier: GPL-3.0-or-later
# Driver for a Good Display GDEY0213B74(-FL11) panel fitted to a Heltec Vision
# Master E213 in place of the stock LCMEN2R13EFC1. 250x122, SSD1680.
#
# Derived from ssd1680e290.py: same API, same deferred-BUSY scheme. Differences:
#   - geometry 122 sources x 250 gates, image from RAM byte 0
#   - init leaves VCOM / gate / source voltages to the panel OTP, and sends
#     0x21 0x00 0x80, following GxEPD2_213_GDEY0213B74
#   - partial refresh uses the panel OTP waveform (mode 0xFF), no LUT upload

import time
import digitalio

_SW_RESET = 0x12
_DRIVER_OUTPUT = 0x01
_DEEP_SLEEP = 0x10
_DATA_ENTRY = 0x11
_TEMP_SENSOR = 0x18
_MASTER_ACTIVATE = 0x20
_UPDATE_CONTROL_2 = 0x22
_WRITE_RAM_BW = 0x24
_WRITE_RAM_OLD = 0x26
_BORDER = 0x3C
_RAM_X_WINDOW = 0x44
_RAM_Y_WINDOW = 0x45
_RAM_X_COUNTER = 0x4E
_RAM_Y_COUNTER = 0x4F

_DISPLAY_UPDATE_1 = 0x21

# Mode bytes for 0x22.
#
#   0xF7  clock, analog, load temperature, load LUT from OTP, display (mode 1),
#         then shut the analog block and clock down. The full, flashing refresh.
#   0xFF  the same, but display mode 2: the partial waveform. Unlike the E290's
#         panel this one carries a partial waveform in OTP, so mode 2 selects
#         it and no LUT is uploaded. The rails still come down afterwards, so
#         the E290 driver's power model holds unchanged.
# Waveshare's 2in13 V4 driver (same SSD1680 panel) uses exactly these two.
# GxEPD2_213_GDEY0213B74 uses 0xFC instead, which leaves the rails up between
# partials: faster back-to-back, worse for a reader that idles between pages.
_MODE_FULL = 0xF7
_MODE_PARTIAL = 0xFF

# Border waveform data for 0x3C, set once at init. A separate name from the
# 0x3C command constant: ssd1680e290.py reuses _BORDER for both, so its init
# sends command 0x05 instead of 0x3C.
_BORDER_WAVEFORM = 0x05

# Image starts at RAM byte 0; the source offset is handled by 0x21 0x00 0x80
# at init, as GxEPD2_213_GDEY0213B74 does. (Do one or the other, not both.)
_X_BYTE_START = 0


class SSD1680GDEY0213B74:
    def __init__(self, spi, cs_pin, dc_pin, reset_pin, busy_pin, baudrate=4000000,
                 keep_powered=True, rotation=1, previous=None):
        self.spi = spi
        self.cs = cs_pin
        self.dc = dc_pin
        self.rst = reset_pin
        self.busy = busy_pin

        self.cs.direction = digitalio.Direction.OUTPUT
        self.dc.direction = digitalio.Direction.OUTPUT
        self.rst.direction = digitalio.Direction.OUTPUT
        self.busy.direction = digitalio.Direction.INPUT

        self.cs.value = True
        self.dc.value = False

        # Native panel orientation: 122 wide, 250 tall, as the stock E213.
        self.width = 122
        self.height = 250
        self.bytes_per_row = 16          # 128 bits: 122 rounded up, 6 unused
        self.buffer_size = self.bytes_per_row * self.height   # 4000

        # The reader draws landscape and this rotates on the way out. It used
        # to draw through a FrameBuffer with rotation set, which put a
        # coordinate transform and a method call behind every lit pixel; a
        # glyph's row of pixels is a run of bits in one byte in landscape, so
        # drawing that way lets the font blit bytes instead. Measured on a page
        # of text, the transpose costs about 0.6x what the per-pixel drawing it
        # replaces did, and the drawing gets cheaper on top of that.
        self.rotation = rotation
        if rotation % 2:
            self.landscape_width = self.height
            self.landscape_height = self.width
        else:
            self.landscape_width = self.width
            self.landscape_height = self.height
        self.landscape_stride = (self.landscape_width + 7) // 8
        self.landscape_buffer_size = self.landscape_stride * self.landscape_height

        # Kept for API compatibility with the E213 driver. It means something
        # slightly different here: there are no rails to leave up between
        # refreshes, so what it controls is whether the controller is put into
        # its 2 uA deep sleep after each update - which costs a re-init (a few
        # ms, no refresh) on the next one.
        self.keep_powered = keep_powered

        # busio.SPI defaults to 100 kHz and every partial refresh shifts out two
        # 4000-byte frames, so the default would cost ~0.75 s of pure clocking
        # per page turn. Configure once and hold the lock: nothing else on this
        # board shares this bus.
        self.baudrate = baudrate
        while not self.spi.try_lock():
            pass
        self.spi.configure(baudrate=baudrate, polarity=0, phase=0)

        # True between starting a refresh and collecting it - see _update().
        self._busy_pending = False
        # Taken from the caller when offered. The reader claims every screen-sized
        # buffer before anything else runs, because this heap does not compact and
        # a screen-sized block asked for late is the one that fails - see the claim
        # block at the top of code.py.
        if previous is not None:
            self.previous_buffer = previous
            # Chunked, not a per-byte loop: 4000 iterations of Python is ~5ms
            # of boot for no reason. Not b"\xFF" * buffer_size either - that
            # allocates a second screen-sized object, which is the thing this
            # whole arrangement exists to avoid.
            _ff = b"\xFF" * 64
            for _i in range(0, self.buffer_size - 63, 64):
                self.previous_buffer[_i:_i + 64] = _ff
            for _i in range((self.buffer_size // 64) * 64, self.buffer_size):
                self.previous_buffer[_i] = 0xFF
        else:
            self.previous_buffer = bytearray(b"\xFF" * self.buffer_size)
        self.asleep = True              # nothing has been initialised yet
        self._init_panel()

    # --- plumbing --------------------------------------------------------
    def send_command(self, command):
        self.dc.value = False
        self.cs.value = False
        self.spi.write(bytes([command]))
        self.cs.value = True

    def send_data(self, data):
        self.dc.value = True
        self.cs.value = False
        if isinstance(data, int):
            self.spi.write(bytes([data]))
        else:
            self.spi.write(data)
        self.cs.value = True

    def reset(self):
        self._busy_pending = False   # a hardware reset ends any refresh
        self.rst.value = False
        time.sleep(0.01)
        self.rst.value = True
        time.sleep(0.01)
        self.wait_busy()

    def wait_busy(self, timeout=20.0):
        # Block while BUSY is asserted.
        #
        #         Note the polarity is the opposite of the E213's panel: the SSD1680
        #         drives BUSY *high* while it is working. Getting this backwards does not
        #         fail loudly - every wait returns instantly and the refreshes simply come
        #         out torn, because data is clocked in while the controller is mid-update.
        #
        start = time.monotonic()
        time.sleep(0.002)
        while self.busy.value:
            if time.monotonic() - start > timeout:
                break
            time.sleep(0.005)

    # --- panel state -----------------------------------------------------
    def _init_panel(self):
        self.reset()
        self.send_command(_SW_RESET)
        self.wait_busy()

        # Gate count: 250 lines, little-endian, third byte selects scan order.
        self.send_command(_DRIVER_OUTPUT)
        self.send_data(bytes([(self.height - 1) & 0xFF,
                              ((self.height - 1) >> 8) & 0xFF,
                              0x00]))

        # X increment, Y increment, address counter walks X first - which is
        # what makes the framebuffer a plain row-major blit.
        self.send_command(_DATA_ENTRY)
        self.send_data(0x03)

        self.send_command(_BORDER)
        self.send_data(_BORDER_WAVEFORM)

        # Source output mode as GxEPD2 sets it. VCOM, gate and source voltages
        # are left to the panel's OTP, which is characterised for this panel.
        self.send_command(_DISPLAY_UPDATE_1)
        self.send_data(bytes([0x00, 0x80]))

        # Use the on-chip temperature sensor to pick the waveform.
        self.send_command(_TEMP_SENSOR)
        self.send_data(0x80)

        self._set_window()
        self.wait_busy()
        self.asleep = False

    def _set_window(self):
        self.send_command(_RAM_X_WINDOW)
        self.send_data(bytes([_X_BYTE_START,
                              _X_BYTE_START + self.bytes_per_row - 1]))
        self.send_command(_RAM_Y_WINDOW)
        self.send_data(bytes([0x00, 0x00,
                              (self.height - 1) & 0xFF,
                              ((self.height - 1) >> 8) & 0xFF]))

    def _set_cursor(self):
        self.send_command(_RAM_X_COUNTER)
        self.send_data(_X_BYTE_START)
        self.send_command(_RAM_Y_COUNTER)
        self.send_data(bytes([0x00, 0x00]))

    def _wake(self):
        if self.asleep:
            self._init_panel()

    def _update(self, mode):
        # Start a refresh and return. Does NOT wait for it to finish.
        #
        #         The panel drives itself from its own RAM once activated - the data is
        #         already clocked out, and nothing on the SPI bus is needed until the
        #         next operation. Blocking here made every refresh cost its full duration
        #         even when the caller had work to do: page turns waited ~0.4 s before
        #         pre-rendering the next page, and an EPUB conversion stopped dead for
        #         half a second on every progress update it drew.
        #
        #         The wait is deferred instead. _wait_ready() collects it at the top of
        #         anything that next touches the panel, so the panel and the CPU overlap
        #         and nobody has to remember to poll.
        #
        self.send_command(_UPDATE_CONTROL_2)
        self.send_data(mode)
        self.send_command(_MASTER_ACTIVATE)
        self._busy_pending = True

    def set_previous(self, native_buf):
        # Tell the driver what is on the panel. Buffers here are native.
        #
        #         Needed after a light sleep, where the driver object is rebuilt from
        #         scratch but the panel still holds the page.
        #
        self.previous_buffer[:] = native_buf

    def _wait_ready(self):
        # Collect a deferred refresh, if one is still running.
        if self._busy_pending:
            self.wait_busy()
            self._busy_pending = False

    def power_down(self):
        # Put the controller in its ~2 uA deep sleep. Call before sleeping.
        #
        #         Coming back needs a hardware reset and a fresh init, which _wake() does
        #         on the next refresh, so this is safe to call at any point.
        #
        self._wait_ready()
        if self.asleep:
            return
        self.send_command(_DEEP_SLEEP)
        self.send_data(0x01)
        time.sleep(0.002)
        self.asleep = True

    def release_bus(self):
        # Hand the SPI bus back. Call before the program exits or sleeps.
        #
        #         The lock is taken once in __init__ and held, which is what keeps each
        #         refresh cheap. The cost is that exiting while still holding it stops
        #         CircuitPython from entering its post-program "press any key to enter the
        #         REPL" wait, leaving a serial host unable to reach the board at all.
        #
        # The panel would finish on its own without the bus, but the caller is
        # usually about to sleep or exit, and a refresh cut short by the rails
        # going down leaves a half-drawn page on screen.
        self._wait_ready()
        try:
            self.spi.unlock()
        except Exception:
            pass

    # --- refreshes -------------------------------------------------------
    def display_full(self, new_buffer):
        # The flashing refresh: every pixel driven, no ghosting left behind.
        self._wait_ready()
        self._wake()

        self._set_window()
        self._set_cursor()
        self.send_command(_WRITE_RAM_BW)
        # Exactly one frame, never more. The reader claims its page buffers
        # before it knows which board this is, so it sizes them for the largest
        # panel it supports - a buffer handed here can be bigger than this
        # panel's frame. Sending the surplus pushes it into the panel's RAM
        # past the end of the image, where it wraps onto the opposite edge:
        # 736 spare bytes is 46 rows of 250, which showed up as a blank stripe
        # down one sixth of the E213.
        self.send_data(memoryview(new_buffer)[:self.buffer_size])

        self._update(_MODE_FULL)

        if not self.keep_powered:
            self.power_down()

        self.previous_buffer[:] = new_buffer

    def display_partial(self, new_buffer):
        # The fast refresh: only pixels that changed are driven.
        #
        #         The controller works out which those are by comparing the new image in
        #         RAM 0x24 against the old one in RAM 0x26, so the old frame is written
        #         out explicitly first. Trusting the controller to still be holding it
        #         would break exactly where it matters - after a light sleep the driver
        #         object is rebuilt from scratch, and the reader hands the previous frame
        #         back through previous_buffer.
        #
        self._wait_ready()
        self._wake()

        self._set_window()
        self._set_cursor()
        self.send_command(_WRITE_RAM_OLD)
        self.send_data(memoryview(self.previous_buffer)[:self.buffer_size])

        self._set_cursor()
        self.send_command(_WRITE_RAM_BW)
        self.send_data(memoryview(new_buffer)[:self.buffer_size])

        self._update(_MODE_PARTIAL)

        if not self.keep_powered:
            self.power_down()

        self.previous_buffer[:] = new_buffer
