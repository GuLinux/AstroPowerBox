# SBC pinout configuration

Set `PINOUT_CONFIG_PATH` to one JSON file containing application roles,
physical `gpio` mappings, and `adc` channels. Paths are relative to the backend
working directory. `gpio_pinout_opi5_ultra.json` is an Orange Pi example;
Raspberry Pi examples are also included. **Verify all chip numbers, pins and
wiring on your board before use.** The default `pinout.json` is for simulation.

```json
{
  "status_led": {"type": "pwm", "pin": "LED"},
  "heaters": [{"type": "pwm", "pin": "PWM1", "temp": {"pin": "TEMP1"}}],
  "outputs": [],
  "buttons": [],
  "gpio": {"LED": "GPIO4_B3", "PWM1": "GPIO3_C2"},
  "adc": {"calibration": 1.0, "TEMP1": {"i2c_bus": 2, "i2c_addr": "0x48", "channel": 0}}
}
```

GPIO names use `GPIO<chip>_<port><offset>`; ports A–D add 0, 8, 16, or 24 to
the offset. ADC readings use the ADS1115 on the specified bus and address.
Optional `fan`, `thermistor`, and per-heater `temp` model settings are supported.
Missing or unreadable ADC hardware is reported as unavailable.

To migrate separate files, copy the old application's roles into the hardware
file, rename its `pinout` mapping to `gpio`, retain its `adc` section, and
select it with `PINOUT_CONFIG_PATH`. Remove `GPIO_CONFIG_PATH`; it is no longer
supported. Install `lgpio` and the backend requirements for physical GPIO.
