// Copyright 2026 Brian Lai
// SPDX-License-Identifier: GPL-2.0-or-later

#include "proto75.h"
#include "ws2812.h"
#include "analog.h"
#include "led_power.h"
#ifdef VIA_ENABLE
#    include "via.h"
#endif

// analogReadPin returns 0 to 1023 on RP2040 (10-bit default).
#define ADC_MAX_COUNT 1023

// The gauge runs across keys 1 through Backspace, one key per 100 mA of budget.
#define GAUGE_ROW 1
#define GAUGE_FIRST_COL 1
#define GAUGE_LENGTH 13
#define GAUGE_STEP_UA 100000
// Green, the hue at the full end of the bar.
#define GAUGE_FULL_HUE 85

// Telemetry prints once a second while debug is on (DB_TOGG).
#define TELEMETRY_INTERVAL_MS 1000

// The lock indicators' LED indices.
#define INDICATOR_CAPS 14
#define INDICATOR_NUM 15
#define INDICATOR_SCROLL 16
// Num, Caps, and Scroll Lock in led_t's raw bits.
#define INDICATOR_LOCK_MASK 0x07
// Never a real indicator state: forces the next check to send a frame.
#define INDICATORS_STALE UINT16_MAX

// The USB daughterboard, set in VIA. The cap is its weakest link minus the controller.
enum daughterboard {
    // JST-SH, 1 A per contact.
    DAUGHTERBOARD_C5_JST,
    // Pico-EZmate, 1.5 A per contact.
    DAUGHTERBOARD_C5_MOLEX,
    // 0.5 A polyfuse.
    DAUGHTERBOARD_S1,
    DAUGHTERBOARD_COUNT,
};

static const uint32_t budget_caps_ua[DAUGHTERBOARD_COUNT] = {950000, 1300000, 450000};

// VIA's value ID for the daughterboard dropdown, on the custom channel.
#define VIA_DAUGHTERBOARD_ID 1

static uint8_t  daughterboard    = DAUGHTERBOARD_C5_JST;
static uint32_t budget_ua        = 950000;
static uint32_t sense_average    = 0;
static rgb_t    frame[RGB_MATRIX_LED_COUNT];
static bool     power_on         = false;
static bool     fault_latched    = false;
static bool     suspended        = false;
static bool     settled          = false;
static bool     was_limited      = false;
static uint32_t power_on_time    = 0;
static bool     gauge_held       = false;
static uint16_t indicators_shown = INDICATORS_STALE;

// Unknown values fall back to the default board. The new budget applies on the next frame.
static void set_daughterboard(uint8_t value) {
    daughterboard = value < DAUGHTERBOARD_COUNT ? value : DAUGHTERBOARD_C5_JST;
    budget_ua     = budget_caps_ua[daughterboard];
}

static void frame_set_color(int index, uint8_t red, uint8_t green, uint8_t blue) {
    frame[index] = (rgb_t){red, green, blue};
}

static void frame_set_color_all(uint8_t red, uint8_t green, uint8_t blue) {
    for (int i = 0; i < RGB_MATRIX_LED_COUNT; i++) {
        frame_set_color(i, red, green, blue);
    }
}

// The lock state and brightness the indicators show, packed so a change is one compare.
static uint16_t indicator_state(void) {
    return (uint16_t)(host_keyboard_led_state().raw & INDICATOR_LOCK_MASK) << 8 | rgb_matrix_get_val();
}

// White at the brightness setting while the lock is on.
static void draw_indicator(int index, bool on) {
    uint8_t value = on ? rgb_matrix_get_val() : 0;
    frame_set_color(index, value, value, value);
}

static void draw_indicators(void) {
    led_t led_state = host_keyboard_led_state();
    draw_indicator(INDICATOR_CAPS, led_state.caps_lock);
    draw_indicator(INDICATOR_NUM, led_state.num_lock);
    draw_indicator(INDICATOR_SCROLL, led_state.scroll_lock);
}

static uint16_t led_millivolts(void) {
    uint32_t count_sum = 0;
    for (int i = 0; i < LED_SENSE_SAMPLES; i++) {
        count_sum += analogReadPin(LED_SENSE_PIN);
    }
    uint32_t adc_mv = count_sum * 3300 / (ADC_MAX_COUNT * LED_SENSE_SAMPLES);
    return adc_mv * 1000 / LED_SENSE_RATIO_PERMILLE;
}

static void frame_flush(void) {
    if (!power_on) {
        return;
    }
    // Nothing goes out while the switch is still ramping up.
    if (!settled) {
        if (timer_elapsed32(power_on_time) < LED_POWER_SETTLE_MS) {
            return;
        }
        settled = true;
    }
    // The indicators go on top of whatever the effect drew there.
    draw_indicators();
    uint32_t cap  = budget_caps_ua[daughterboard];
    sense_average = led_power_smooth(sense_average, led_millivolts());
    // The MIN applies a lowered cap right away.
    budget_ua            = led_power_adapt(MIN(budget_ua, cap), sense_average >> LED_SENSE_SMOOTH_SHIFT, cap, was_limited);
    uint32_t channel_sum = 0;
    for (int i = 0; i < RGB_MATRIX_LED_COUNT; i++) {
        channel_sum += frame[i].r + frame[i].g + frame[i].b;
    }
    uint16_t scale = led_power_scale(channel_sum, RGB_MATRIX_LED_COUNT, budget_ua);
    was_limited    = scale < 256;
    for (int i = 0; i < RGB_MATRIX_LED_COUNT; i++) {
        ws2812_set_color(i, (frame[i].r * scale) >> 8, (frame[i].g * scale) >> 8, (frame[i].b * scale) >> 8);
    }
    ws2812_flush();
    indicators_shown = indicator_state();
}

const rgb_matrix_driver_t rgb_matrix_driver = {
    .init          = ws2812_init,
    .set_color     = frame_set_color,
    .set_color_all = frame_set_color_all,
    .flush         = frame_flush,
};

static void set_power(bool on) {
    if (on == power_on) {
        return;
    }
    if (!on) {
        ws2812_set_color_all(0, 0, 0);
        ws2812_flush();
        // The flush returns while DMA still sends the frame. Wait it out before EN cuts the LEDs' power. The PIO then
        // holds LED_DATA low, so the LEDs aren't powered through the data line.
        wait_us(RGB_MATRIX_LED_COUNT * 24 * WS2812_TIMING / 1000 + WS2812_TRST_US);
    }
    gpio_write_pin(LED_POWER_EN_PIN, on);
    power_on         = on;
    power_on_time    = timer_read32();
    settled          = false;
    sense_average    = 0;
    indicators_shown = INDICATORS_STALE;
}

// True while QMK draws no effect (lighting off, idle timeout, or suspend). It sends one dark frame then stops flushing.
static bool keys_dark(void) {
    return !rgb_matrix_is_enabled() || rgb_matrix_get_suspend_state() || (RGB_MATRIX_TIMEOUT > 0 && last_input_activity_elapsed() > RGB_MATRIX_TIMEOUT);
}

// Prints the LED power state for `qmk console`. Each main loop runs one matrix scan, so loops per second is the scan rate.
static void telemetry_task(void) {
    static uint32_t last_time  = 0;
    static uint32_t loop_count = 0;
    loop_count++;
    if (timer_elapsed32(last_time) < TELEMETRY_INTERVAL_MS) {
        return;
    }
    if (debug_enable) {
        uint16_t led_mv = sense_average >> LED_SENSE_SMOOTH_SHIFT;
        uprintf("led: power %u, fault %u, limited %u, %u mV, budget %lu mA, board %u, %lu scans/s\n", power_on, fault_latched, was_limited, led_mv, budget_ua / 1000, daughterboard, loop_count);
    }
    last_time  = timer_read32();
    loop_count = 0;
}

bool process_record_kb(uint16_t keycode, keyrecord_t *record) {
    if (!process_record_user(keycode, record)) {
        return false;
    }
    // The lighting toggle also clears an LED power fault.
    if (keycode == RM_TOGG && record->event.pressed) {
        fault_latched = false;
    }
    if (keycode == LED_GAUGE) {
        gauge_held = record->event.pressed;
        return false;
    }
    return true;
}

// Draws the gauge over the keymap's indicators. The bar shades from red at key 1 to green at Backspace.
bool rgb_matrix_indicators_advanced_kb(uint8_t led_min, uint8_t led_max) {
    if (!rgb_matrix_indicators_advanced_user(led_min, led_max)) {
        return false;
    }
    if (!gauge_held) {
        return true;
    }
    uint8_t lit_count = (budget_ua + GAUGE_STEP_UA / 2) / GAUGE_STEP_UA;
    for (uint8_t i = 0; i < GAUGE_LENGTH; i++) {
        uint8_t index = g_led_config.matrix_co[GAUGE_ROW][GAUGE_FIRST_COL + i];
        if (index < led_min || index >= led_max) {
            continue;
        }
        uint8_t value = i < lit_count ? RGB_MATRIX_MAXIMUM_BRIGHTNESS : 0;
        rgb_t   rgb   = hsv_to_rgb((hsv_t){i * GAUGE_FULL_HUE / (GAUGE_LENGTH - 1), 255, value});
        rgb_matrix_set_color(index, rgb.r, rgb.g, rgb.b);
    }
    return true;
}

void keyboard_pre_init_kb(void) {
    gpio_set_pin_output(LED_POWER_EN_PIN);
    gpio_write_pin_low(LED_POWER_EN_PIN);
    gpio_set_pin_input_high(LED_POWER_FAULT_PIN);
    keyboard_pre_init_user();
}

// A fresh EEPROM block reads as zeros: C5 JST.
void keyboard_post_init_kb(void) {
    uint8_t stored = DAUGHTERBOARD_C5_JST;
    eeconfig_read_kb_datablock(&stored, 0, sizeof(stored));
    set_daughterboard(stored);
    keyboard_post_init_user();
}

void housekeeping_task_kb(void) {
    static bool     fault_low      = false;
    static uint32_t fault_low_time = 0;
    // Latch only a fault that stays low, not noise on the trace.
    if (power_on && !gpio_read_pin(LED_POWER_FAULT_PIN)) {
        if (!fault_low) {
            fault_low      = true;
            fault_low_time = timer_read32();
        } else if (timer_elapsed32(fault_low_time) >= LED_FAULT_DEBOUNCE_MS) {
            fault_latched = true;
        }
    } else {
        fault_low = false;
    }
    // LED_5V stays on with the keys dark: the indicators still need it.
    set_power(!suspended && !fault_latched);
    if (keys_dark() && indicator_state() != indicators_shown) {
        frame_flush();
    }
    telemetry_task();
    housekeeping_task_user();
}

void suspend_power_down_kb(void) {
    suspended = true;
    set_power(false);
    suspend_power_down_user();
}

void suspend_wakeup_init_kb(void) {
    suspended = false;
    suspend_wakeup_init_user();
}

#ifdef VIA_ENABLE
// The Daughterboard dropdown in VIA's Lighting menu. data is [command, channel, value ID, value].
void via_custom_value_command_kb(uint8_t *data, uint8_t length) {
    uint8_t *command_id = &data[0];
    uint8_t *value      = &data[3];
    if (data[1] != id_custom_channel || data[2] != VIA_DAUGHTERBOARD_ID) {
        *command_id = id_unhandled;
        return;
    }
    switch (*command_id) {
        case id_custom_set_value:
            set_daughterboard(*value);
            break;
        case id_custom_get_value:
            *value = daughterboard;
            break;
        case id_custom_save:
            eeconfig_update_kb_datablock(&daughterboard, 0, sizeof(daughterboard));
            break;
        default:
            *command_id = id_unhandled;
            break;
    }
}
#endif
