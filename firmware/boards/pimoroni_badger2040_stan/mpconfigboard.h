// This file is part of the CircuitPython project: https://circuitpython.org
//
// SPDX-FileCopyrightText: Copyright (c) 2021 Scott Shawcroft for Adafruit Industries
//
// SPDX-License-Identifier: MIT

#pragma once

#define MICROPY_HW_BOARD_NAME "Pimoroni Badger 2040"
#define MICROPY_HW_MCU_NAME "rp2040"

// Status LED
#define MICROPY_HW_LED_STATUS (&pin_GPIO25)

#define DEFAULT_UART_BUS_TX (&pin_GPIO0)
#define DEFAULT_UART_BUS_RX (&pin_GPIO1)

#define DEFAULT_I2C_BUS_SDA (&pin_GPIO4)
#define DEFAULT_I2C_BUS_SCL (&pin_GPIO5)

#define DEFAULT_SPI_BUS_SCK (&pin_GPIO18)
#define DEFAULT_SPI_BUS_MOSI (&pin_GPIO19)
#define DEFAULT_SPI_BUS_MISO (&pin_GPIO16)

// Skip the 1-second safe mode wait for faster button wake
#undef CIRCUITPY_SKIP_SAFE_MODE_WAIT
#define CIRCUITPY_SKIP_SAFE_MODE_WAIT (1)

// Make alarm.light_sleep_until_alarms() gate the chip properly instead of
// idling at 125 MHz. Measured on this board before the change: 25 mA busy,
// 16 mA "asleep". See the comment on RP_LIGHTSLEEP_EN0_MASK_REST in
// ports/raspberrypi/common-hal/alarm/__init__.c.
//
// Here rather than in mpconfigboard.mk deliberately. A define in the .mk is
// dropped silently on the espressif port for want of CFLAGS_BOARD, which
// cost an afternoon on the E290 - the firmware builds, names itself
// correctly and still spins. The header is the one that cannot go quiet.
#define CIRCUITPY_RP2_REAL_LIGHT_SLEEP (1)