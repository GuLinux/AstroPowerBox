import pytest
import json
import os
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import boards.cpython.gpio as gpio


class _Callback:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class _Lgpio:
    BOTH_EDGES = 3

    def __init__(self):
        self.calls = []
        self.reads = {}
        self.callbacks = []

    def gpiochip_open(self, chip):
        self.calls.append(('open', chip))
        return chip

    def gpiochip_close(self, handle):
        self.calls.append(('close', handle))

    def gpio_claim_output(self, handle, line):
        self.calls.append(('claim_output', handle, line))

    def gpio_write(self, handle, line, value):
        self.calls.append(('write', handle, line, value))

    def tx_pwm(self, handle, line, frequency, duty):
        self.calls.append(('pwm', handle, line, frequency, duty))

    def gpio_get_mode(self, handle, line):
        self.calls.append(('get_mode', handle, line))
        return 0

    def gpio_claim_alert(self, handle, line, edges, mode):
        self.calls.append(('claim_alert', handle, line, edges, mode))

    def gpio_read(self, handle, line):
        return self.reads.get((handle, line), 1)

    def callback(self, handle, line, edges, callback):
        handle = _Callback()
        self.callbacks.append((line, callback, handle))
        return handle


class _PinConfig:
    adc_calibration = 1.0

    def get_gpio_pin(self, pin_name):
        return {
            'DIGITAL': 'GPIO1_B3',
            'PWM': 'GPIO2_C4',
            'BUTTON': 'GPIO0_A5',
        }[pin_name]

    def get_adc_config(self, pin_name):
        assert pin_name == 'ANALOG'
        return {'i2c_bus': 2, 'i2c_addr': '0x48', 'channel': 2}


@pytest.fixture
def fake_adc_bus(monkeypatch):
    import adafruit_extended_bus

    buses = []

    class FakeI2C:
        MASTER = 0

        def __init__(self, bus_id, mode, baudrate):
            self.bus_id = bus_id
            self.writes = []
            self.addresses = []
            buses.append(self)

        def writeto(self, address, data, **_kwargs):
            self.addresses.append(address)
            self.writes.append(bytes(data))

        def writeto_then_readfrom(self, address, data, result, **_kwargs):
            self.addresses.append(address)
            value = 0x8000 if data[0] == 1 else 10000
            result[0:2] = value.to_bytes(2, 'big')

    monkeypatch.setattr(adafruit_extended_bus, '_I2C', FakeI2C)
    monkeypatch.setattr(adafruit_extended_bus, 'path', SimpleNamespace(exists=lambda path: path == '/dev/i2c-2'))
    monkeypatch.setattr(gpio.AnalogInputPin, '_ads_instances', {})
    return buses


@pytest.fixture
def fake_gpio(monkeypatch, fake_adc_bus):
    fake_lgpio = _Lgpio()
    monkeypatch.setattr(gpio, 'lgpio', fake_lgpio)
    monkeypatch.setattr(gpio, '_pin_config', _PinConfig())
    return fake_lgpio


def test_gpio_import_does_not_access_i2c():
    code = textwrap.dedent('''
        import builtins
        import os

        original_open = os.open
        original_import = builtins.__import__

        def guarded_open(path, *args, **kwargs):
            if os.fsdecode(path).startswith('/dev/i2c-'):
                raise AssertionError(f'unexpected I2C access: {path}')
            return original_open(path, *args, **kwargs)

        def guarded_import(name, *args, **kwargs):
            if name == 'ADS1x15':
                raise AssertionError('legacy ADC dependency imported')
            return original_import(name, *args, **kwargs)

        os.open = guarded_open
        builtins.__import__ = guarded_import
        import boards.cpython.gpio
        import board_compat
        import board
    ''')
    env = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(__file__)))
    env.pop('SIMULATOR_GPIO', None)
    result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_parse_gpio_pin_validates_and_calculates_line_offsets():
    assert gpio._parse_gpio_pin('gpio2_c4') == (2, 20)

    with pytest.raises(ValueError, match='Invalid GPIO format'):
        gpio._parse_gpio_pin('invalid')


def test_digital_output_writes_changes_and_notifies_callbacks(fake_gpio):
    pin = gpio.DigitalOutputPin('DIGITAL')
    changes = []
    pin.on_level_changed(changes.append)

    pin.duty = 0.5
    pin.duty = 1.0
    pin.on = False

    assert pin.is_pwm is False
    assert pin.duty == 0.0
    assert changes == [True, False]
    assert ('claim_output', 1, 11) in fake_gpio.calls
    assert ('write', 1, 11, 1) in fake_gpio.calls
    assert ('write', 1, 11, 0) in fake_gpio.calls


def test_pwm_output_clamps_duty_and_notifies_callbacks(fake_gpio):
    pin = gpio.PWMOutputPin('PWM', frequency=250)
    changes = []
    pin.on_duty_changed(changes.append)

    pin.duty = 1.5
    pin.duty = 1.0
    pin.on = False

    assert pin.is_pwm is True
    assert pin.duty == 0.0
    assert changes == [1.0, 0.0]
    assert ('pwm', 2, 20, 250, 100.0) in fake_gpio.calls
    assert ('pwm', 2, 20, 250, 0.0) in fake_gpio.calls


@pytest.mark.parametrize(
    ('pin_class', 'name', 'claim', 'chip', 'line', 'mapping'),
    [
        (gpio.DigitalOutputPin, 'DIGITAL', 'gpio_claim_output', 1, 11, 'GPIO1_B3'),
        (gpio.PWMOutputPin, 'PWM', 'gpio_claim_output', 2, 20, 'GPIO2_C4'),
        (gpio.ButtonPin, 'BUTTON', 'gpio_claim_alert', 0, 5, 'GPIO0_A5'),
    ],
)
def test_gpio_claim_failure_reports_location_and_closes_handle(
    fake_gpio, monkeypatch, pin_class, name, claim, chip, line, mapping
):
    def fail(*_args):
        raise RuntimeError('GPIO busy')

    monkeypatch.setattr(fake_gpio, claim, fail)
    with pytest.raises(RuntimeError) as error:
        pin_class(name)

    assert f'{mapping} (/dev/gpiochip{chip} line {line})' in str(error.value)
    assert 'GPIO busy' in str(error.value)
    assert 'gpioinfo' in str(error.value)
    assert ('close', chip) in fake_gpio.calls


def test_button_and_analog_input_use_hardware_adapters(fake_gpio, fake_adc_bus):
    button = gpio.ButtonPin('BUTTON')
    fake_gpio.reads[(0, 5)] = 0
    changes = []
    button.on_level_changed(changes.append)
    line, callback, first_handle = fake_gpio.callbacks[-1]
    callback(0, line, 0, 0)
    button.on_level_changed(changes.append)

    analog = gpio.AnalogInputPin('ANALOG')

    assert button.value is True
    assert changes == [True]
    assert first_handle.cancelled is True
    assert analog.value == pytest.approx(1.25)
    assert analog.ads.gain == 1
    assert [bus.bus_id for bus in fake_adc_bus] == [2]
    assert set(fake_adc_bus[0].addresses) == {0x48}
    config_write = fake_adc_bus[0].writes[-1]
    assert config_write[0] == 1
    config = int.from_bytes(config_write[1:], 'big')
    assert config & 0x0E00 == 0x0200
    assert config & 0x7000 == 0x6000


def test_analog_input_reuses_device_on_same_bus_and_address(monkeypatch, fake_adc_bus):
    monkeypatch.setattr(gpio, '_pin_config', _PinConfig())

    first = gpio.AnalogInputPin('ANALOG')
    second = gpio.AnalogInputPin('ANALOG')
    assert first.ads is second.ads
    assert [bus.bus_id for bus in fake_adc_bus] == [2]


def test_analog_input_separates_devices_by_address(monkeypatch, fake_adc_bus):
    class TwoDevices(_PinConfig):
        def get_adc_config(self, pin_name):
            return {'i2c_bus': 2, 'i2c_addr': '0x48' if pin_name == 'A' else '0x49', 'channel': 0}

    monkeypatch.setattr(gpio, '_pin_config', TwoDevices())
    first = gpio.AnalogInputPin('A')
    second = gpio.AnalogInputPin('B')

    assert first.ads is not second.ads
    assert [set(bus.addresses) for bus in fake_adc_bus] == [{0x48}, {0x49}]


def test_analog_input_applies_adc_calibration_factor(monkeypatch, fake_adc_bus):
    class _CalibratedPinConfig(_PinConfig):
        adc_calibration = 1.5

    monkeypatch.setattr(gpio, '_pin_config', _CalibratedPinConfig())

    analog = gpio.AnalogInputPin('ANALOG')
    assert analog.value == pytest.approx(1.875)


def test_direct_gpio_and_shared_adc_settings_use_hardware_adapters(fake_gpio, fake_adc_bus):
    gpio.PWMOutputPin('GPIO2_C4')
    analog = gpio.AnalogInputPin({'i2c_bus': 2, 'i2c_addr': '0x48', 'channel': 2, 'calibration': 1.52})
    second = gpio.AnalogInputPin({'i2c_bus': 2, 'i2c_addr': '0x48', 'channel': 0})

    assert ('claim_output', 2, 20) in fake_gpio.calls
    assert analog.value == pytest.approx(1.25 * 1.52)
    assert analog.ads is second.ads
    assert [bus.bus_id for bus in fake_adc_bus] == [2]


def test_analog_input_reports_missing_i2c_bus(monkeypatch, fake_adc_bus):
    import adafruit_extended_bus

    monkeypatch.setattr(gpio, '_pin_config', _PinConfig())
    monkeypatch.setattr(adafruit_extended_bus, 'path', SimpleNamespace(exists=lambda _path: False))

    with pytest.raises(ValueError, match='/dev/i2c-2'):
        gpio.AnalogInputPin('ANALOG')
    assert fake_adc_bus == []


def test_analog_input_reports_missing_adc(monkeypatch, fake_adc_bus):
    import adafruit_extended_bus

    closed_buses = []
    deinit = adafruit_extended_bus.ExtendedI2C.deinit

    def track_deinit(bus):
        if hasattr(bus, '_i2c'):
            closed_buses.append(bus._i2c.bus_id)
        deinit(bus)

    def fail_probe(*_args, **_kwargs):
        raise OSError('device unavailable')

    monkeypatch.setattr(gpio, '_pin_config', _PinConfig())
    monkeypatch.setattr(adafruit_extended_bus.ExtendedI2C, 'deinit', track_deinit)
    monkeypatch.setattr(adafruit_extended_bus._I2C, 'writeto', fail_probe)
    monkeypatch.setattr(adafruit_extended_bus._I2C, 'readfrom_into', fail_probe, raising=False)

    with pytest.raises(ValueError, match='No I2C device at address: 0x48'):
        gpio.AnalogInputPin('ANALOG')
    assert gpio.AnalogInputPin._ads_instances == {}
    assert closed_buses == [2]


def test_analog_input_rejects_invalid_channel(monkeypatch, fake_adc_bus):
    class InvalidChannel(_PinConfig):
        def get_adc_config(self, pin_name):
            return {'i2c_bus': 2, 'i2c_addr': '0x48', 'channel': 4}

    monkeypatch.setattr(gpio, '_pin_config', InvalidChannel())

    with pytest.raises(ValueError, match='Invalid ADS1115 channel'):
        gpio.AnalogInputPin('ANALOG')
    assert fake_adc_bus == []


def test_pin_config_loads_adc_calibration_from_adc_section(tmp_path):
    config_file = tmp_path / 'gpio_pinout.json'
    config_file.write_text(json.dumps({
        'gpio': {'DIGITAL': 'GPIO1_B3'},
        'adc': {
            'calibration': 1.52,
            'ANALOG': {'i2c_bus': 1, 'i2c_addr': '0x48', 'channel': 0},
        },
    }))

    pin_config = gpio.PinConfig(str(config_file))

    assert pin_config.adc_calibration == pytest.approx(1.52)