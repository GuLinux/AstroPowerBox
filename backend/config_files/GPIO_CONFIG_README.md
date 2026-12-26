# SBC pinout configuration

Set `PINOUT_CONFIG_PATH` to one JSON file defining application roles with
inline GPIOs and named ADCs. Paths are relative to the backend working
directory. `gpio_pinout_opi5_ultra.json` is an Orange Pi example;
Raspberry Pi examples are also included. **Verify all chip numbers, pins and
wiring on your board before use.** The default `pinout.json` is for simulation.

```json
{
  "adc": {"adc0": {"i2c_bus": 2, "i2c_addr": "0x48", "calibration": 1.0}},
  "power_monitor": {"type": "ina219", "i2c_bus": 2, "i2c_addr": "0x40", "shunt_ohms": 0.04},
  "ambient_sensor": {"type": "sht4x", "i2c_bus": 2, "i2c_addr": "0x44"},
  "status_led": {"type": "pwm", "gpio": "GPIO4_B3"},
  "heaters": [{
    "type": "pwm", "gpio": "GPIO3_C2",
    "temp": {"adc": "adc0:0"}
  }],
  "outputs": [],
  "buttons": [{"gpio": "GPIO1_A1"}]
}
```

GPIO names use `GPIO<chip>_<port><offset>`; ports A–D add 0, 8, 16, or 24 to
the offset. Temperature inputs reference an ADS1115 by name and channel 0–3.
Each device's optional `calibration` scales its voltage (default 1.0). ADC
inputs cannot be used as outputs.
Optional `fan`, `thermistor`, and per-heater `temp` model settings are supported.
Missing or unreadable ADC hardware is reported as unavailable.

`power_monitor` is optional. Its `shunt_ohms` must match the installed shunt;
0.04 Ω is the ESP32 reference value, not a verified value for every HAT.
Current is calculated from shunt voltage and resistance, and power from bus
voltage and current. Readings are unavailable on I²C errors or in simulation;
battery charge estimation is not implemented. The INA219 and ADS1115 can use
the same I²C bus at different addresses.

`ambient_sensor` is optional. Set `type` to `sht31` (SHT3x, address `0x44` or
`0x45`) or `sht4x`, and configure the bus and address for the installed
hardware; the address shown is an example, not a verified HAT
address. It supplies ambient temperature, humidity and dewpoint; readings are
unavailable on I²C errors, stale samples or in simulation.

Automatic heater modes require a valid heater temperature; dewpoint mode also
requires an available ambient dewpoint. On sensor loss the software turns the
output off and does not automatically resume it. A Linux process or I²C bus
can stall or stop, so these checks are not a substitute for independent
hardware over-temperature and output protection.

`GPIO busy` means a line could not be claimed, independently of `/dev`
permissions. Run `gpioinfo` (from the libgpiod tools) to inspect line usage and
consumer names; another process or a kernel driver may own it. The Orange Pi
example's status LED uses `GPIO4_B3`, interpreted as `/dev/gpiochip4` line
11. Chip numbering can differ from SoC bank numbering: verify the controller,
line, and wiring before selecting a free pin. Do not disable a device or
change its pin without checking what uses it.

Existing unified files with named `pin` fields and top-level `gpio` and `adc`
mappings still work. To migrate, replace each output or button's `pin` with
its mapped `gpio` value, define named ADC devices, and replace each
temperature `pin` with an `adc` reference such as `adc0:0`. Remove
`GPIO_CONFIG_PATH`; separate mapping files are no longer supported.
