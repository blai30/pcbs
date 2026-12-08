// Copyright 2026 Brian Lai
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

// Extra startup margin for the 12 MHz crystal.
#define RP2040_XOSC_STARTUP_DELAY_MULTIPLIER 64

// Press reset twice within 200 ms to enter the bootloader. Every start waits out that window first.
#define RP2040_BOOTLOADER_DOUBLE_TAP_RESET
#define RP2040_BOOTLOADER_DOUBLE_TAP_RESET_TIMEOUT 200U

// The custom driver skips the automatic WS2812 LED count.
#define WS2812_LED_COUNT RGB_MATRIX_LED_COUNT

// TPS2553 LED power switch. LED_FAULT is open drain and active low.
#define LED_POWER_EN_PIN GP17
#define LED_POWER_FAULT_PIN GP19

// Time for the TPS2553's soft start before the first frame.
#define LED_POWER_SETTLE_MS 5

// LED_FAULT must stay low this long to latch. The TPS2553 holds a real fault for at least 7.5 ms.
#define LED_FAULT_DEBOUNCE_MS 4

// LED_5V through 15k over 10k: the ADC sees 0.4 of it.
#define LED_SENSE_PIN GP29
#define LED_SENSE_RATIO_PERMILLE 400
// ADC samples averaged per LED voltage reading, to cut noise against the 100 mV band.
#define LED_SENSE_SAMPLES 4

// The daughterboard setting: one byte of keyboard EEPROM.
#define EECONFIG_KB_DATA_SIZE 1
