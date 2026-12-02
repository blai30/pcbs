// Copyright 2026 Brian Lai
// SPDX-License-Identifier: GPL-2.0-or-later

#include QMK_KEYBOARD_H

enum layers {
    BASE,
    FN,
};

const uint16_t PROGMEM keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    [BASE] = LAYOUT(
        KC_ESC,  KC_F1,   KC_F2,   KC_F3,   KC_F4,   KC_F5,   KC_F6,   KC_F7,   KC_F8,   KC_F9,   KC_F10,  KC_F11,  KC_F12,  KC_F13,
        KC_GRV,  KC_1,    KC_2,    KC_3,    KC_4,    KC_5,    KC_6,    KC_7,    KC_8,    KC_9,    KC_0,    KC_MINS, KC_EQL,  KC_BSPC, KC_INS,
        KC_TAB,  KC_Q,    KC_W,    KC_E,    KC_R,    KC_T,    KC_Y,    KC_U,    KC_I,    KC_O,    KC_P,    KC_LBRC, KC_RBRC, KC_BSLS, KC_DEL,
        KC_CAPS, KC_A,    KC_S,    KC_D,    KC_F,    KC_G,    KC_H,    KC_J,    KC_K,    KC_L,    KC_SCLN, KC_QUOT, KC_ENT,           KC_PGUP,
        KC_LSFT, KC_Z,    KC_X,    KC_C,    KC_V,    KC_B,    KC_N,    KC_M,    KC_COMM, KC_DOT,  KC_SLSH, KC_RSFT, KC_UP,            KC_PGDN,
        KC_LCTL, KC_LGUI, KC_LALT,                            KC_SPC,           KC_RALT, MO(FN),  KC_RCTL, KC_LEFT, KC_DOWN, KC_RGHT
    ),
    [FN] = LAYOUT(
        QK_BOOT, _______, QK_LOCK, _______, _______, KC_MPLY, KC_MPRV, KC_MNXT, _______, _______, KC_PSCR, KC_SCRL, KC_PAUS, _______,
        _______, _______, _______, _______, _______, _______, _______, KC_P7,   KC_P8,   KC_P9,   KC_MUTE, KC_VOLD, KC_VOLU, DB_TOGG, RM_TOGG,
        _______, _______, _______, _______, _______, _______, _______, KC_P4,   KC_P5,   KC_P6,   _______, _______, _______, LED_GAUGE,_______,
        KC_NUM,  _______, _______, _______, _______, _______, _______, KC_P1,   KC_P2,   KC_P3,   _______, _______, _______,          KC_HOME,
        _______, _______, _______, _______, _______, _______, _______, KC_P0,   _______, _______, _______, _______, RM_VALU,          KC_END,
        _______, _______, _______,                            _______,          _______, _______, _______, RM_PREV, RM_VALD, RM_NEXT
    ),
};

// Lock indicator keys by matrix position.
#define CAPS_ROW 3
#define CAPS_COL 0
#define F11_ROW 0
#define F11_COL 11

// Indicator color as hue and saturation (white). The driver's current limit scales it with the rest of the frame.
#define INDICATOR_HUE 0
#define INDICATOR_SAT 0

static void light_key(uint8_t row, uint8_t col, uint8_t led_min, uint8_t led_max) {
    uint8_t index = g_led_config.matrix_co[row][col];
    if (index < led_min || index >= led_max) {
        return;
    }
    rgb_t rgb = hsv_to_rgb((hsv_t){INDICATOR_HUE, INDICATOR_SAT, RGB_MATRIX_MAXIMUM_BRIGHTNESS});
    rgb_matrix_set_color(index, rgb.r, rgb.g, rgb.b);
}

// While Fn is held, darkens every key without an Fn action. Reads the live keymap, so it follows VIA remaps.
static void draw_fn_hints(uint8_t led_min, uint8_t led_max) {
    if (!layer_state_is(FN)) {
        return;
    }
    for (uint8_t row = 0; row < MATRIX_ROWS; row++) {
        for (uint8_t col = 0; col < MATRIX_COLS; col++) {
            uint8_t index = g_led_config.matrix_co[row][col];
            if (index < led_min || index >= led_max) {
                continue;
            }
            // Held keys stay lit, Fn included.
            keypos_t key = {.row = row, .col = col};
            if (keymap_key_to_keycode(FN, key) == KC_TRNS && !matrix_is_on(row, col)) {
                rgb_matrix_set_color(index, 0, 0, 0);
            }
        }
    }
}

bool rgb_matrix_indicators_advanced_user(uint8_t led_min, uint8_t led_max) {
    draw_fn_hints(led_min, led_max);

    led_t led_state = host_keyboard_led_state();

    // The Caps key shows Num Lock while Fn is held (Fn+Caps is NumLk).
    bool caps_key_on = layer_state_is(FN) ? led_state.num_lock : led_state.caps_lock;
    if (caps_key_on) {
        light_key(CAPS_ROW, CAPS_COL, led_min, led_max);
    }
    if (led_state.scroll_lock) {
        light_key(F11_ROW, F11_COL, led_min, led_max);
    }
    // True lets the keyboard draw the LED gauge on top.
    return true;
}
