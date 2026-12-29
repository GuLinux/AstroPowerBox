import json
import logging
import math
import os
import time
from protocols.typing_compat import Callable
import protocols.gpio
from config import Config
from button_actions import MAX_BUTTONS
from pwm_control import automatic_duty
import protocols.wifi_manager
import protocols.config_storage
from status_led import StatusLed
from board_compat import ConfigStorage, WiFiManager, pinout_config_path, gpio, asyncio, simulator_gpio
from boards.cpython.ambient_sensor import AmbientSensor
from boards.cpython.power_monitor import PowerMonitor

logger = logging.getLogger(__name__)


class Board:
    config_storage: protocols.config_storage.ConfigStorage
    config: Config
    wifi_manager: protocols.wifi_manager.WiFiManager
    pinout_config: dict
    pin_states: dict
    fan_pin_id: str | None
    heater_temperature_pin_names: dict[str, str | dict]
    heater_temperature_pins: dict[str, protocols.gpio.AnalogInputPin]
    heater_temperature_models: dict[str, dict]
    temperature_stream_interval_s: float

    def on_pin_update(self, callback: Callable[[dict], None]) -> None:
        self._pin_update_listeners.append(callback)

    def pin_status_snapshot(self) -> dict:
        self.__refresh_heater_temperatures()
        return {
            'pins': list(self.pin_states.values())
        }

    def pin_event_snapshot(self) -> dict:
        self.__refresh_heater_temperatures()
        return self.__build_pin_event_snapshot()

    async def start(self):
        self.apply_fan_duty()
        if len(getattr(self, 'heater_temperature_pins', {})) > 0:
            self._temperature_control_task = asyncio.create_task(self.__temperature_stream_loop())
            await asyncio.sleep(0)
        self.restore_pwm_outputs_at_startup()
        if getattr(self, 'ambient_sensor', None) is not None:
            asyncio.create_task(self.__ambient_stream_loop())
        await self.status_led.start()

    def __init__(self):
        self.config_storage = ConfigStorage()
        self.config = Config(self.config_storage)
        self.wifi_manager = WiFiManager(self.config)
        self._pin_update_listeners: list[Callable[[dict], None]] = []
        self.pin_states = {}
        self.output_pins = {}
        self._active_pwm_profiles = {}
        self._pending_startup_profiles = {}
        self._temperature_control_task = None
        self.button_pins = {}
        self._button_listeners = []
        self.fan_pin_id = None
        self.heater_temperature_pin_names = {}
        self.heater_temperature_pins = {}
        self.heater_temperature_models = {}
        self.temperature_stream_interval_s = 2.0

        self.pinout_config_file = pinout_config_path
        try:
            with open(self.pinout_config_file, 'r') as pinout_config_file:
                logger.info('Loading pinout file: %s', self.pinout_config_file)
                self.pinout_config = json.load(pinout_config_file)
        except (OSError, ValueError, UnicodeError) as error:
            raise RuntimeError(f"Cannot load pinout configuration '{self.pinout_config_file}': {error}") from error
        if not isinstance(self.pinout_config, dict):
            raise RuntimeError(f"Invalid pinout configuration '{self.pinout_config_file}': root must be an object")
        try:
            pinout_section = self.pinout_config.get('pinout', {})
            if not isinstance(pinout_section, dict):
                raise ValueError('pinout must be an object')
            for section, keys in (
                (self.pinout_config, ('heaters', 'outputs', 'buttons')),
                (pinout_section, ('pwm_outputs', 'buttons')),
            ):
                for key in keys:
                    if key in section and not isinstance(section[key], list):
                        raise ValueError(f'{key} must be an array')
            output_configs = self.__collect_output_configs()
            button_configs = self.__collect_button_configs()
            if len(button_configs) > MAX_BUTTONS:
                raise ValueError(f'at most {MAX_BUTTONS} buttons are supported')
            for _, role, output_cfg in output_configs:
                if not isinstance(output_cfg, dict) or 'type' not in output_cfg:
                    raise ValueError('each output must specify type and gpio')
                self.__gpio_value(output_cfg)
                self.__resolve_temperature_pin_name(role, output_cfg)
            if not any(pin_id == 'status_led' for pin_id, _, _ in output_configs):
                raise ValueError('missing status_led output definition')
            power_config = self.pinout_config.get('power_monitor')
            power_monitor = PowerMonitor(power_config) if power_config is not None else None
            ambient_config = self.pinout_config.get('ambient_sensor')
            ambient_sensor = AmbientSensor(ambient_config) if ambient_config is not None else None
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise RuntimeError(f"Invalid pinout configuration '{self.pinout_config_file}': {error}") from error

        self.power_monitor = None if simulator_gpio else power_monitor
        self.ambient_sensor = None if simulator_gpio else ambient_sensor
        self.ambient_reading = None
        self._ambient_updated_at = 0.0
        self.__load_gpio_pin_definitions()
        configured_pins = {}
        for pin_id, role, output_cfg in output_configs:
            self.__log_pin_initialization(configured_pins, pin_id, role, output_cfg['type'], self.__gpio_value(output_cfg))
            output_pin = self.__load_output(pin_id, role, output_cfg)
            self.__register_output_pin(pin_id, role, output_pin)
            self.output_pins[pin_id] = output_pin

            temperature_pin_name = self.__resolve_temperature_pin_name(role, output_cfg)
            if temperature_pin_name is not None:
                self.heater_temperature_pin_names[pin_id] = temperature_pin_name
                self.heater_temperature_models[pin_id] = self.__resolve_thermistor_model(output_cfg)

        for pin_id, button_pin_name in button_configs:
            self.__log_pin_initialization(configured_pins, pin_id, 'button', 'input', button_pin_name)
            button_pin = self.__load_button(pin_id, button_pin_name)
            self.button_pins[pin_id] = button_pin
            self.__register_button_pin(pin_id, button_pin)

        self.status_led = StatusLed(self.output_pins['status_led'], self.config)
        self.wifi_manager.on_connecting = lambda: self.status_led.wifi_connecting()
        self.wifi_manager.on_station_connected = lambda _: self.status_led.status_ok()
        self.wifi_manager.on_ap_started = lambda _: self.status_led.wifi_failed()
        self.__load_heater_temperature_pins()
        self.__refresh_heater_temperatures()

    def has_fan_output(self) -> bool:
        return self.fan_pin_id is not None and self.fan_pin_id in self.output_pins

    def apply_fan_duty(self) -> None:
        if not self.has_fan_output():
            return

        fan_pin = self.output_pins[self.fan_pin_id]
        duty = max(0.0, min(1.0, float(self.config.fan_duty)))
        fan_pin.duty = duty

    def set_fan_duty(self, duty: float) -> None:
        self.config.fan_duty = duty
        self.apply_fan_duty()

    def restore_pwm_outputs_at_startup(self) -> None:
        config = getattr(self, 'config', None)
        pwm_output_startup = getattr(config, 'pwm_output_startup', {}) if config is not None else {}
        for pin_id, profile in pwm_output_startup.items():
            output_pin = self.output_pins.get(pin_id)
            if output_pin is None or not output_pin.is_pwm:
                continue
            mode = str(profile.get('mode', 'fixed')) if isinstance(profile, dict) else 'fixed'
            if mode in ('target_temperature', 'dewpoint'):
                output_pin.duty = 0.0
                if not self.has_temperature_sensor(pin_id) or (
                        mode == 'dewpoint' and getattr(self, 'ambient_sensor', None) is None):
                    logger.warning("Not restoring PWM mode for '%s': required sensor not configured", pin_id)
                else:
                    self._pending_startup_profiles[pin_id] = profile
                continue
            if mode != 'fixed':
                output_pin.duty = 0.0
                continue

            duty_value = 0.0
            if isinstance(profile, dict):
                if 'max_duty' in profile:
                    duty_value = float(profile.get('max_duty', 0.0))
                elif 'duty' in profile:
                    duty_value = float(profile.get('duty', 0.0))
            output_pin.duty = max(0.0, min(1.0, duty_value))

        self._restore_pending_pwm()

    def _restore_pending_pwm(self):
        # A successful restore removes the profile from the pending set
        for pin_id, profile in list(getattr(self, '_pending_startup_profiles', {}).items()):
            try:
                self.set_automatic_pwm(pin_id, profile)
            except ValueError as error:
                logger.debug("Waiting to restore PWM mode for '%s': %s", pin_id, error)

    def set_pwm_output_startup(self, pin_id: str, profile: dict | None, apply_at_startup: bool) -> None:
        startup = dict(self.config.pwm_output_startup)
        if apply_at_startup:
            startup[pin_id] = dict(profile or {})
        else:
            startup.pop(pin_id, None)
        self.config.pwm_output_startup = startup
        self.config.save()

    def clear_automatic_pwm(self, pin_id):
        getattr(self, '_active_pwm_profiles', {}).pop(pin_id, None)
        getattr(self, '_pending_startup_profiles', {}).pop(pin_id, None)

    def set_automatic_pwm(self, pin_id, profile):
        if not self.automatic_pwm_available():
            raise ValueError('Automatic mode requires a running temperature control loop')
        if not self.has_temperature_sensor(pin_id):
            raise ValueError('Automatic mode requires valid settings and sensor readings')
        self.__refresh_heater_temperatures()
        temperature = self.pin_states.get(pin_id, {}).get('temperature')
        duty = automatic_duty(profile, temperature, self.get_ambient_reading())
        if duty is None:
            raise ValueError('Automatic mode requires valid settings and sensor readings')
        self.clear_automatic_pwm(pin_id)
        self._active_pwm_profiles[pin_id] = dict(profile)
        self.output_pins[pin_id].duty = duty

    def automatic_pwm_available(self):
        task = getattr(self, '_temperature_control_task', None)
        return task is not None and not task.done()

    def regulate_automatic_pwm(self, *, refresh=True):
        if refresh:
            self.__refresh_heater_temperatures()
        for pin_id, profile in list(self._active_pwm_profiles.items()):
            temperature = self.pin_states.get(pin_id, {}).get('temperature')
            duty = automatic_duty(profile, temperature, self.get_ambient_reading())
            if duty is None:
                logger.warning("Sensor unavailable for '%s'; switching automatic PWM off", pin_id)
                self.clear_automatic_pwm(pin_id)
                duty = 0.0
            self.output_pins[pin_id].duty = duty

    def has_temperature_sensor(self, pin_id: str) -> bool:
        return pin_id in getattr(self, 'heater_temperature_pins', {})
        

    def __load_output(self, pin_id: str, role: str, config: dict):
        pin_name = self.__gpio_value(config)
        try:
            if config['type'] == 'pwm':
                return gpio.PWMOutputPin(pin_name)
            return gpio.DigitalOutputPin(pin_name)
        except Exception as error:
            raise RuntimeError(
                f"Failed to initialize {role} pin '{pin_id}' configured as '{pin_name}': {error}"
            ) from error

    def __load_button(self, pin_id: str, pin_name: str):
        try:
            return gpio.ButtonPin(pin_name)
        except Exception as error:
            raise RuntimeError(
                f"Failed to initialize button pin '{pin_id}' configured as '{pin_name}': {error}"
            ) from error

    def __log_pin_initialization(self, configured_pins: dict, pin_id: str, role: str, pin_type: str, pin_name):
        previous_pin = configured_pins.get(pin_name)
        if previous_pin:
            logger.debug(
                "Pin '%s' (%s, %s) reuses configured pin '%s' already used by '%s'",
                pin_id, role, pin_type, pin_name, previous_pin,
            )
        else:
            logger.debug(
                "Initializing pin '%s' (%s, %s) configured as '%s'",
                pin_id, role, pin_type, pin_name,
            )
            configured_pins[pin_name] = pin_id

    def __collect_output_configs(self) -> list[tuple[str, str, dict]]:
        output_configs: list[tuple[str, str, dict]] = []

        status_led = self.pinout_config.get('status_led')
        if isinstance(status_led, dict):
            output_configs.append(('status_led', 'status_led', status_led))

        for index, heater in enumerate(self.pinout_config.get('heaters', [])):
            output_configs.append((f'heater_{index}', 'heater', heater))

        for index, output in enumerate(self.pinout_config.get('outputs', [])):
            output_configs.append((f'output_{index}', 'output', output))

        fan_output = self.__resolve_fan_output_config()
        if fan_output is not None:
            output_configs.append(('fan', 'fan', fan_output))
            self.fan_pin_id = 'fan'

        pinout_section = self.pinout_config.get('pinout', {})
        if isinstance(pinout_section, dict):
            status_led = pinout_section.get('status_led')
            if 'status_led' not in [pin_id for pin_id, _, _ in output_configs] and status_led is not None:
                if isinstance(status_led, dict):
                    output_configs.append(('status_led', 'status_led', status_led))
                else:
                    output_configs.append(('status_led', 'status_led', {'type': 'digital', 'pin': status_led}))

            for index, output in enumerate(pinout_section.get('pwm_outputs', [])):
                role = 'heater' if str(output.get('type', '')).lower() == 'heater' else 'output'
                config = {'type': 'pwm', 'pin': output['pin']}
                if 'thermistor_pin' in output:
                    config['thermistor_pin'] = output.get('thermistor_pin')
                output_configs.append((output.get('name', f'{role}_{index}'), role, config))

        return output_configs

    def __resolve_fan_output_config(self) -> dict | None:
        fan = self.pinout_config.get('fan')
        if isinstance(fan, dict):
            return fan

        pinout_section = self.pinout_config.get('pinout', {})
        if isinstance(pinout_section, dict):
            fan = pinout_section.get('fan')
            if isinstance(fan, dict):
                return fan

        # Backward compatibility for legacy pinout files.
        fan_pwm = self.pinout_config.get('fan_pwm')
        if fan_pwm is not None:
            if isinstance(fan_pwm, dict):
                return fan_pwm
            return {'type': 'pwm', 'pin': fan_pwm}

        if isinstance(pinout_section, dict):
            fan_pwm = pinout_section.get('fan_pwm')
            if fan_pwm is not None:
                if isinstance(fan_pwm, dict):
                    return fan_pwm
                return {'type': 'pwm', 'pin': fan_pwm}

        return None

    def __resolve_temperature_pin_name(self, role: str, output_cfg: dict) -> str | dict | None:
        if role != 'heater':
            return None

        temp_pin = output_cfg.get('temp')
        if isinstance(temp_pin, dict):
            if str(temp_pin.get('type', 'thermistor')).lower() != 'thermistor':
                return None
            if 'adc' in temp_pin:
                reference = temp_pin['adc']
                if not isinstance(reference, str) or reference.count(':') != 1 or 'pin' in temp_pin:
                    raise ValueError('temperature adc must be a device:channel reference and cannot be combined with pin')
                name, channel = reference.split(':')
                if not name or channel not in ('0', '1', '2', '3'):
                    raise ValueError('temperature adc must reference a device and channel from 0 to 3')
                devices = self.pinout_config.get('adc')
                adc = devices.get(name) if isinstance(devices, dict) else None
                if not isinstance(adc, dict):
                    raise ValueError(f"temperature adc device '{name}' is not defined")
                if not {'i2c_bus', 'i2c_addr'} <= adc.keys() or 'channel' in adc:
                    raise ValueError(f"adc device '{name}' requires i2c_bus and i2c_addr, but no channel")
                return {**adc, 'channel': int(channel)}
            pin_name = temp_pin.get('pin')
            if pin_name not in (None, ''):
                return str(pin_name)
            return None

        if temp_pin not in (None, ''):
            return str(temp_pin)

        thermistor_pin = output_cfg.get('thermistor_pin')
        if thermistor_pin in (None, '', -1):
            return None
        return str(thermistor_pin)

    def __resolve_thermistor_model(self, output_cfg: dict) -> dict:
        defaults = {
            'beta': 3950.0,
            'r0': 10000.0,
            't0_c': 25.0,
            'series_resistor': 10000.0,
            'vcc': 3.3,
            'wiring': 'ntc_to_gnd',
        }

        global_model = self.pinout_config.get('thermistor')
        if isinstance(global_model, dict):
            defaults.update(global_model)

        pinout_section = self.pinout_config.get('pinout', {})
        if isinstance(pinout_section, dict):
            nested_global_model = pinout_section.get('thermistor')
            if isinstance(nested_global_model, dict):
                defaults.update(nested_global_model)

        temp_pin = output_cfg.get('temp')
        if isinstance(temp_pin, dict):
            defaults.update(temp_pin)

        local_model = output_cfg.get('thermistor')
        if isinstance(local_model, dict):
            defaults.update(local_model)

        model = {}
        for key in ['beta', 'r0', 't0_c', 'series_resistor', 'vcc']:
            try:
                model[key] = float(defaults[key])
            except Exception:
                model[key] = float({
                    'beta': 3950.0,
                    'r0': 10000.0,
                    't0_c': 25.0,
                    'series_resistor': 10000.0,
                    'vcc': 3.3,
                }[key])

        model['wiring'] = str(defaults.get('wiring', 'ntc_to_gnd')).lower()
        model['type'] = str(defaults.get('type', 'thermistor')).lower()
        return model

    def __voltage_to_temperature_c(self, voltage: float, model: dict) -> float | None:
        vcc = model['vcc']
        if voltage <= 0.0 or voltage >= vcc:
            return None

        series_resistor = model['series_resistor']
        if model.get('wiring') == 'ntc_to_vcc':
            resistance = series_resistor * (vcc - voltage) / voltage
        else:
            resistance = series_resistor * voltage / (vcc - voltage)

        if resistance <= 0.0:
            return None

        t0_k = model['t0_c'] + 273.15
        beta = model['beta']
        r0 = model['r0']

        try:
            inv_t = (1.0 / t0_k) + (1.0 / beta) * math.log(resistance / r0)
            temperature_k = 1.0 / inv_t
            return temperature_k - 273.15
        except Exception:
            return None

    def __load_heater_temperature_pins(self) -> None:
        self.heater_temperature_pins = {}
        for pin_id, pin_name in self.heater_temperature_pin_names.items():
            try:
                self.heater_temperature_pins[pin_id] = gpio.AnalogInputPin(pin_name)
            except Exception as error:
                logger.warning(
                    "Failed to initialize heater temperature sensor for '%s' configured as '%s': %s",
                    pin_id,
                    pin_name,
                    error,
                )

    def __refresh_heater_temperatures(self) -> bool:
        changed = False
        for pin_id, sensor in self.heater_temperature_pins.items():
            pin_state = self.pin_states.get(pin_id)
            if not isinstance(pin_state, dict):
                continue

            previous_value = pin_state.get('temperature')
            try:
                voltage = float(sensor.value)
                model = self.heater_temperature_models.get(pin_id, self.__resolve_thermistor_model({}))
                temperature_c = self.__voltage_to_temperature_c(voltage, model)
                pin_state['temperature'] = round(float(temperature_c), 2) if temperature_c is not None else None
                # logger.debug(
                #     "Heater '%s' raw voltage=%.4fV mapped temperature=%sC",
                #     pin_id,
                #     voltage,
                #     'None' if pin_state['temperature'] is None else f"{pin_state['temperature']:.2f}",
                # )
            except Exception as error:
                pin_state['temperature'] = None
                logger.warning("Failed reading heater temperature for '%s': %s", pin_id, error)

            if pin_state.get('temperature') != previous_value:
                changed = True

        return changed

    def __build_pin_event_snapshot(self) -> dict:
        event = {}
        for pin_id, state in self.pin_states.items():
            if pin_id == 'status_led':
                continue

            pin_data = {'on': bool(state.get('on', False))}
            if 'duty' in state:
                pin_data['duty'] = state.get('duty', 0.0)
            if 'temperature' in state:
                pin_data['temperature'] = state.get('temperature')
            event[pin_id] = pin_data

        return event

    async def __temperature_stream_loop(self):
        try:
            while True:
                changed = self.__refresh_heater_temperatures()
                self.regulate_automatic_pwm(refresh=False)
                self._restore_pending_pwm()
                if changed and len(self._pin_update_listeners) > 0:
                    event = self.__build_pin_event_snapshot()
                    for callback in self._pin_update_listeners:
                        callback(event)
                await asyncio.sleep(self.temperature_stream_interval_s)
        finally:
            self._temperature_control_task = None
            for pin_id in list(self._active_pwm_profiles):
                self.clear_automatic_pwm(pin_id)
                try:
                    self.output_pins[pin_id].duty = 0.0
                except Exception:
                    logger.exception("Failed to switch off automatic PWM '%s'", pin_id)

    async def __ambient_stream_loop(self):
        while True:
            self.ambient_reading = await asyncio.to_thread(self.ambient_sensor.read)
            self._ambient_updated_at = time.monotonic()
            self._restore_pending_pwm()
            await asyncio.sleep(5)

    def get_ambient_reading(self):
        if time.monotonic() - getattr(self, '_ambient_updated_at', 0) > 15:
            return None
        return getattr(self, 'ambient_reading', None)

    def __collect_button_configs(self) -> list[tuple[str, str]]:
        button_configs: list[tuple[str, str]] = []

        for index, button in enumerate(self.pinout_config.get('buttons', [])):
            if isinstance(button, str):
                button_configs.append((f'button_{index}', button))
            elif isinstance(button, dict):
                button_configs.append((button.get('name', f'button_{index}'), self.__gpio_value(button)))
            else:
                raise ValueError('each button must specify gpio')

        pinout_section = self.pinout_config.get('pinout', {})
        if isinstance(pinout_section, dict):
            for index, button in enumerate(pinout_section.get('buttons', [])):
                if isinstance(button, dict):
                    button_configs.append((button.get('name', f'button_{len(button_configs) + index}'), button['pin']))

        return button_configs

    @staticmethod
    def __gpio_value(config: dict):
        if ('gpio' in config) == ('pin' in config):
            raise ValueError('specify exactly one of gpio or legacy pin')
        value = config.get('gpio', config.get('pin'))
        if value is None or value == '':
            raise ValueError('gpio cannot be empty')
        if 'gpio' in config and not isinstance(value, str):
            raise ValueError('gpio must be a string')
        return value

    def __register_output_pin(self, pin_id: str, role: str, output_pin):
        if output_pin.is_pwm:
            output_pin.on_duty_changed(lambda duty, ref=pin_id, pin_role=role: self.__publish_pin_state(ref, pin_role, 'pwm', duty))
            output_pin.duty = 0.0
            self.__publish_pin_state(pin_id, role, 'pwm', output_pin.duty)
            return

        output_pin.on_level_changed(lambda on, ref=pin_id, pin_role=role: self.__publish_pin_state(ref, pin_role, 'digital', on))
        output_pin.on = False
        self.__publish_pin_state(pin_id, role, 'digital', output_pin.on)

    def __register_button_pin(self, pin_id: str, button_pin):
        def changed(pressed, ref=pin_id):
            self.__publish_pin_state(ref, 'button', 'button', pressed)
            for listener in self._button_listeners:
                listener(ref, pressed)

        button_pin.on_level_changed(changed)
        self.__publish_pin_state(pin_id, 'button', 'button', button_pin.value)

    def on_button(self, callback: Callable[[str, bool], None]) -> None:
        self._button_listeners.append(callback)

    def __publish_pin_state(self, pin_id: str, role: str, kind: str, value):
        pin_state: dict[str, object] = {
            'id': pin_id,
            'role': role,
            'kind': kind,
        }
        if kind == 'pwm':
            pin_state['duty'] = value
            pin_state['on'] = value > 0
        else:
            pin_state['on'] = bool(value)

        self.pin_states[pin_id] = pin_state
        if pin_id == 'status_led':
            return

        event = self.pin_event_snapshot()
        for callback in self._pin_update_listeners:
            callback(event)

    def __load_gpio_pin_definitions(self):
        if not hasattr(gpio, '_get_pin_config'):
            return

        if os.environ.get('GPIO_CONFIG_PATH'):
            raise RuntimeError('GPIO_CONFIG_PATH is no longer supported; merge GPIO mappings into PINOUT_CONFIG_PATH')
        pin_config = gpio.PinConfig(self.pinout_config_file)
        outputs = self.__collect_output_configs()
        buttons = self.__collect_button_configs()
        try:
            for _, _, config in outputs:
                gpio._parse_gpio_pin(gpio._resolve_gpio_pin(self.__gpio_value(config), pin_config))
            for _, pin_name in buttons:
                gpio._parse_gpio_pin(gpio._resolve_gpio_pin(pin_name, pin_config))
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise RuntimeError(f"Invalid GPIO mapping in '{self.pinout_config_file}': {error}") from error
        gpio._pin_config = pin_config
