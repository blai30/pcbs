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

// Fn hint hues by what the key does, on QMK's 0 to 255 hue scale. Anything else shows white.
#define HINT_FIRMWARE_HUE 0
#define HINT_SYSTEM_HUE 43
#define HINT_NUMPAD_HUE 85
#define HINT_MEDIA_HUE 170
#define HINT_LIGHTING_HUE 191

// Set by a lighting key under Fn. Hides the hints until Fn is released, so the effect being adjusted shows in full.
static bool adjusting_lighting = false;

bool process_record_user(uint16_t keycode, keyrecord_t *record) {
    if (record->event.pressed && IS_QK_LIGHTING(keycode)) {
        adjusting_lighting = true;
    }
    return true;
}

layer_state_t layer_state_set_user(layer_state_t state) {
    if (!layer_state_cmp(state, FN)) {
        adjusting_lighting = false;
    }
    return state;
}

// Follows the brightness setting.
static hsv_t hint_color(uint16_t keycode) {
    uint8_t value = rgb_matrix_get_val();
    switch (keycode) {
        case QK_BOOT:
        case QK_LOCK:
        case DB_TOGG:
            return (hsv_t){HINT_FIRMWARE_HUE, 255, value};
        case KC_PSCR:
        case KC_SCRL:
        case KC_PAUS:
        case KC_HOME:
        case KC_END:
            return (hsv_t){HINT_SYSTEM_HUE, 255, value};
        case KC_NUM ... KC_KP_DOT:
            return (hsv_t){HINT_NUMPAD_HUE, 255, value};
        case LED_GAUGE:
            return (hsv_t){HINT_LIGHTING_HUE, 255, value};
    }
    if (IS_CONSUMER_KEYCODE(keycode)) {
        return (hsv_t){HINT_MEDIA_HUE, 255, value};
    }
    if (IS_QK_LIGHTING(keycode)) {
        return (hsv_t){HINT_LIGHTING_HUE, 255, value};
    }
    return (hsv_t){0, 0, value};
}

// While Fn is held, colors each key with an Fn action by category and darkens the rest. Reads the live keymap, so it follows VIA remaps.
static void draw_fn_hints(uint8_t led_min, uint8_t led_max) {
    if (!layer_state_is(FN) || adjusting_lighting) {
        return;
    }
    for (uint8_t row = 0; row < MATRIX_ROWS; row++) {
        for (uint8_t col = 0; col < MATRIX_COLS; col++) {
            uint8_t index = g_led_config.matrix_co[row][col];
            if (index < led_min || index >= led_max) {
                continue;
            }
            keypos_t key     = {.row = row, .col = col};
            uint16_t keycode = keymap_key_to_keycode(FN, key);
            if (keycode != KC_TRNS) {
                rgb_t rgb = hsv_to_rgb(hint_color(keycode));
                rgb_matrix_set_color(index, rgb.r, rgb.g, rgb.b);
            } else if (!matrix_is_on(row, col)) {
                // Held keys keep the effect, Fn included.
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
