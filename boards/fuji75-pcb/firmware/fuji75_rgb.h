// Copyright 2026 Brian Lai
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "quantum.h"

enum fuji75_keycodes {
    // Hold to show the LED current budget on the number row, one key per 100 mA. VIA lists it as a custom keycode.
    LED_GAUGE = QK_KB_0,
};
