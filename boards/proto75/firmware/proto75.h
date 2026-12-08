// Copyright 2026 Brian Lai
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "quantum.h"

enum proto75_keycodes {
    // Hold to show the LED current budget on keys 1 through Backspace, one key per 100 mA. VIA lists it as a custom keycode.
    LED_GAUGE = QK_KB_0,
};
