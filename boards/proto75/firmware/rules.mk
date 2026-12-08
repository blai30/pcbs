# The custom RGB matrix driver in proto75.c wraps the WS2812 driver.
WS2812_DRIVER_REQUIRED = yes
ANALOG_DRIVER_REQUIRED = yes
SRC += led_power.c

# LED power telemetry for `qmk console`, printed only while debug is on (DB_TOGG).
CONSOLE_ENABLE = yes
