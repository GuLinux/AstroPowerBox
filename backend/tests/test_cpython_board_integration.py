import importlib
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import board
import board_compat
from boards.cpython.json_config_storage import JsonConfigStorage


def test_board_compat_rejects_micropython(monkeypatch):
    implementation = vars(sys.implementation).copy()
    implementation['name'] = 'micropython'
    monkeypatch.setattr(sys, 'implementation', SimpleNamespace(**implementation))
    monkeypatch.setattr(sys, 'platform', 'esp32')

    with pytest.raises(RuntimeError, match='Unsupported Python implementation: micropython'):
        runpy.run_path(board_compat.__file__)


class _Lgpio:
    BOTH_EDGES = 3

    def __init__(self):
        self.writes = []
        self.pwm = []
        self.callbacks = []

    def gpiochip_open(self, chip):
        return chip

    def gpiochip_close(self, _handle):
        return None

    def gpio_claim_output(self, *_args):
        return None

    def gpio_write(self, handle, line, value):
        self.writes.append((handle, line, value))

    def tx_pwm(self, handle, line, frequency, duty):
        self.pwm.append((handle, line, frequency, duty))

    def gpio_get_mode(self, *_args):
        return 0

    def gpio_claim_alert(self, *_args):
        return None

    def gpio_read(self, *_args):
        return 1

    def callback(self, _handle, line, _edges, callback):
        self.callbacks.append((line, callback))
        return type('Callback', (), {'cancel': lambda self: None})()


@pytest.fixture
def cpython_board(monkeypatch, tmp_path):
    pinout_path = tmp_path / 'pinout.json'
    pinout_path.write_text(
        json.dumps(
            {
                'status_led': {'type': 'pwm', 'pin': 'LED'},
                'outputs': [
                    {'type': 'digital', 'pin': 'POWER'},
                    {'type': 'pwm', 'pin': 'PWM'},
                ],
                'buttons': ['BUTTON'],
                'gpio': {
                    'LED': 'GPIO0_A1',
                    'POWER': 'GPIO0_A2',
                    'PWM': 'GPIO0_A3',
                    'BUTTON': 'GPIO0_A4',
                }
            }
        )
    )
    original_config_path = JsonConfigStorage.CONFIG_FILE_PATH

    try:
        with monkeypatch.context() as environment:
            environment.delenv('SIMULATOR_GPIO', raising=False)
            environment.delenv('GPIO_CONFIG_PATH', raising=False)
            environment.setenv('PINOUT_CONFIG_PATH', str(pinout_path))
            environment.setattr(JsonConfigStorage, 'CONFIG_FILE_PATH', str(tmp_path / 'config.json'))

            importlib.reload(board_compat)
            board_module = importlib.reload(board)
            fake_lgpio = _Lgpio()
            environment.setattr(board_compat.gpio, 'lgpio', fake_lgpio)
            environment.setattr(board_compat.gpio, '_pin_config', None)
            yield board_module.Board(), fake_lgpio
    finally:
        JsonConfigStorage.CONFIG_FILE_PATH = original_config_path
        importlib.reload(board_compat)
        importlib.reload(board)


def test_cpython_board_composes_real_gpio_adapters_and_publishes_events(cpython_board):
    board_instance, fake_lgpio = cpython_board
    events = []
    board_instance.on_pin_update(events.append)

    board_instance.output_pins['output_0'].on = True
    board_instance.output_pins['output_1'].duty = 0.6

    assert (0, 2, 1) in fake_lgpio.writes
    assert (0, 3, 1000, 60.0) in fake_lgpio.pwm
    assert events[-1]['output_1'] == {
        'duty': 0.6,
        'on': True,
    }

    button_line, button_callback = fake_lgpio.callbacks[-1]
    button_callback(0, button_line, 0, 0)

    assert events[-1]['button_0'] == {
        'on': True,
    }


def test_board_reports_the_gpio_line_that_could_not_be_claimed(monkeypatch, cpython_board):
    instance, fake_lgpio = cpython_board

    def fail(*_args):
        raise RuntimeError('GPIO busy')

    monkeypatch.setattr(fake_lgpio, 'gpio_claim_output', fail)
    with pytest.raises(RuntimeError, match=r"status_led.*LED.*GPIO0_A1 \(/dev/gpiochip0 line 1\).*GPIO busy"):
        type(instance)()


def test_orange_pi_pinout_uses_same_file_for_roles_gpio_and_adc(monkeypatch, tmp_path):
    backend_dir = Path(__file__).resolve().parents[1]
    with monkeypatch.context() as environment:
        environment.chdir(backend_dir)
        environment.delenv('SIMULATOR_GPIO', raising=False)
        environment.delenv('GPIO_CONFIG_PATH', raising=False)
        environment.setenv('PINOUT_CONFIG_PATH', 'config_files/gpio_pinout_opi5_ultra.json')
        environment.setattr(JsonConfigStorage, 'CONFIG_FILE_PATH', str(tmp_path / 'config.json'))
        importlib.reload(board_compat)
        board_module = importlib.reload(board)
        fake_lgpio = _Lgpio()
        environment.setattr(board_compat.gpio, 'lgpio', fake_lgpio)
        adc_configs = []

        class FakeAnalog:
            def __init__(self, config):
                adc_configs.append(config)
                self.value = 2.0

        environment.setattr(board_compat.gpio, 'AnalogInputPin', FakeAnalog)
        instance = board_module.Board()
        assert instance.power_monitor.bus_number == 2
        assert instance.power_monitor.address == 0x40
        assert instance.power_monitor.shunt_ohms == 0.04
        assert (4, 11, 1000, 0) in fake_lgpio.pwm
        assert (3, 18, 1000, 0) in fake_lgpio.pwm
        assert set(instance.output_pins) == {'status_led', 'fan', 'heater_0', 'heater_1',
                                             'output_0', 'output_1', 'output_2', 'output_3'}
        assert [(entry['i2c_bus'], entry['channel'], entry['calibration']) for entry in adc_configs] == [
            (2, 0, 1.52), (2, 1, 1.52),
        ]
    importlib.reload(board_compat)
    importlib.reload(board)


@pytest.mark.parametrize('filename', ['gpio_pinout.json', 'gpio_pinout_rpi4.json', 'gpio_pinout_rpi5.json'])
def test_raspberry_pi_examples_initialize_named_adc_mappings(monkeypatch, cpython_board, filename):
    instance, fake_lgpio = cpython_board
    path = Path(__file__).resolve().parents[1] / 'config_files' / filename
    monkeypatch.setattr(board, 'pinout_config_path', str(path))
    adc_configs = []

    class FakeAnalog:
        def __init__(self, config):
            adc_configs.append(config)
            self.value = 2.0

    monkeypatch.setattr(board_compat.gpio, 'AnalogInputPin', FakeAnalog)
    instance = type(instance)()

    assert (0, 21, 1000, 0) in fake_lgpio.pwm
    assert (0, 17, 1000, 0) in fake_lgpio.pwm
    assert set(instance.heater_temperature_pins) == {'heater_0', 'heater_1'}
    assert [(config['i2c_bus'], config['channel']) for config in adc_configs] == [(1, 0), (1, 1)]


@pytest.mark.parametrize('device_name', ['adc1', 'calibration'])
def test_named_adc_references_select_device_channel_and_calibration(
    monkeypatch, cpython_board, tmp_path, device_name
):
    instance, _ = cpython_board
    path = tmp_path / 'pinout.json'
    path.write_text(json.dumps({
        'status_led': {'type': 'pwm', 'gpio': 'GPIO0_A1'},
        'heaters': [
            {'type': 'pwm', 'gpio': 'GPIO0_A2', 'temp': {'adc': 'adc0:3'}},
            {'type': 'pwm', 'gpio': 'GPIO0_A3', 'temp': {'adc': f'{device_name}:1'}},
        ],
        'adc': {
            'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48', 'calibration': 1.52},
            device_name: {'i2c_bus': 1, 'i2c_addr': '0x49', 'calibration': 0.9},
        },
    }))
    monkeypatch.setattr(board, 'pinout_config_path', str(path))
    adc_configs = []

    class FakeAnalog:
        def __init__(self, config):
            adc_configs.append(config)
            self.value = 2.0

    monkeypatch.setattr(board_compat.gpio, 'AnalogInputPin', FakeAnalog)
    instance = type(instance)()

    assert set(instance.heater_temperature_pins) == {'heater_0', 'heater_1'}
    assert adc_configs == [
        {'i2c_bus': 2, 'i2c_addr': '0x48', 'calibration': 1.52, 'channel': 3},
        {'i2c_bus': 1, 'i2c_addr': '0x49', 'calibration': 0.9, 'channel': 1},
    ]


def test_named_adc_references_read_channels_and_reuse_devices(monkeypatch, cpython_board, tmp_path):
    instance, _ = cpython_board
    path = tmp_path / 'pinout.json'
    path.write_text(json.dumps({
        'status_led': {'type': 'pwm', 'gpio': 'GPIO0_A1'},
        'heaters': [
            {'type': 'pwm', 'gpio': 'GPIO0_A2', 'temp': {'adc': 'adc0:0'}},
            {'type': 'pwm', 'gpio': 'GPIO0_A3', 'temp': {'adc': 'adc0:1'}},
            {'type': 'pwm', 'gpio': 'GPIO0_A4', 'temp': {'adc': 'adc1:3'}},
        ],
        'adc': {
            'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48', 'calibration': 1.5},
            'adc1': {'i2c_bus': 1, 'i2c_addr': '0x49', 'calibration': 0.5},
        },
    }))
    monkeypatch.setattr(board, 'pinout_config_path', str(path))
    devices = []

    class FakeBus:
        def __init__(self, number):
            self.number = number

        def deinit(self):
            pass

    class FakeADC:
        def __init__(self, bus, address, gain):
            devices.append((bus.number, address, gain))

    class FakeAnalog:
        def __init__(self, adc, channel):
            self.voltage = 1.0 + channel * 0.5

    monkeypatch.setitem(sys.modules, 'adafruit_extended_bus', SimpleNamespace(ExtendedI2C=FakeBus))
    monkeypatch.setitem(sys.modules, 'adafruit_ads1x15', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'adafruit_ads1x15.ads1115', SimpleNamespace(ADS1115=FakeADC))
    monkeypatch.setitem(sys.modules, 'adafruit_ads1x15.analog_in', SimpleNamespace(AnalogIn=FakeAnalog))
    monkeypatch.setattr(board_compat.gpio.AnalogInputPin, '_ads_instances', {})
    instance = type(instance)()

    assert devices == [(2, 0x48, 1), (1, 0x49, 1)]
    assert [instance.heater_temperature_pins[f'heater_{i}'].value for i in range(3)] == [1.5, 2.25, 1.25]


def test_ina219_and_ads1115_use_same_configured_bus(monkeypatch, cpython_board, tmp_path):
    instance, _ = cpython_board
    path = tmp_path / 'shared-i2c.json'
    path.write_text(json.dumps({
        'status_led': {'type': 'pwm', 'gpio': 'GPIO0_A1'},
        'heaters': [{'type': 'pwm', 'gpio': 'GPIO0_A2', 'temp': {'adc': 'adc0:0'}}],
        'adc': {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}},
        'power_monitor': {'type': 'ina219', 'i2c_bus': 2, 'i2c_addr': '0x40', 'shunt_ohms': 0.04},
    }))
    monkeypatch.setattr(board, 'pinout_config_path', str(path))
    devices = []

    class FakeBus:
        def __init__(self, number):
            self.number = number

        def deinit(self):
            pass

    class FakeADC:
        def __init__(self, bus, address, gain):
            devices.append((bus.number, address))

    class FakeAnalog:
        def __init__(self, adc, channel):
            self.voltage = 2.0

    class FakeINA:
        def __init__(self, bus, addr):
            devices.append((bus.number, addr))
            self.bus_voltage = 12.0
            self.shunt_voltage = 0.08

    monkeypatch.setitem(sys.modules, 'adafruit_extended_bus', SimpleNamespace(ExtendedI2C=FakeBus))
    monkeypatch.setitem(sys.modules, 'adafruit_ads1x15', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'adafruit_ads1x15.ads1115', SimpleNamespace(ADS1115=FakeADC))
    monkeypatch.setitem(sys.modules, 'adafruit_ads1x15.analog_in', SimpleNamespace(AnalogIn=FakeAnalog))
    monkeypatch.setitem(sys.modules, 'adafruit_ina219', SimpleNamespace(INA219=FakeINA))
    monkeypatch.setattr(board_compat.gpio.AnalogInputPin, '_ads_instances', {})

    instance = type(instance)()
    assert instance.heater_temperature_pins['heater_0'].value == 2.0
    assert instance.power_monitor.read()['current'] == 2.0
    assert devices == [(2, 0x48), (2, 0x40)]


def test_obsolete_separate_gpio_config_fails_clearly(monkeypatch, cpython_board):
    instance, _ = cpython_board
    monkeypatch.setenv('GPIO_CONFIG_PATH', '/old/gpio.json')
    with pytest.raises(RuntimeError, match='GPIO_CONFIG_PATH is no longer supported'):
        instance._Board__load_gpio_pin_definitions()


def test_missing_gpio_mapping_fails_before_initializing_any_pins(monkeypatch, cpython_board, tmp_path):
    instance, fake_lgpio = cpython_board
    path = tmp_path / 'incomplete.json'
    path.write_text(json.dumps({'gpio': {'LED': 'GPIO0_A1'}}))
    instance.pinout_config_file = str(path)
    before = list(fake_lgpio.pwm), list(fake_lgpio.writes)

    with pytest.raises(RuntimeError, match="Invalid GPIO mapping.*Pin POWER not found"):
        instance._Board__load_gpio_pin_definitions()

    assert (fake_lgpio.pwm, fake_lgpio.writes) == before


@pytest.mark.parametrize('status, heater', [
    ({'type': 'pwm', 'gpio': 'GPIO0_A1', 'pin': 'LED'}, None),
    ({'type': 'pwm', 'gpio': 'GPIO0_A1'},
     {'type': 'pwm', 'gpio': 'GPIO0_A2', 'temp': {'adc': 'adc0:0', 'pin': 'ANALOG'}}),
])
def test_conflicting_pin_definitions_fail_before_opening_pins(monkeypatch, cpython_board, tmp_path, status, heater):
    instance, fake_lgpio = cpython_board
    path = tmp_path / 'conflicting.json'
    path.write_text(json.dumps({
        'status_led': status,
        'heaters': [heater] if heater else [],
        'adc': {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}},
    }))
    monkeypatch.setattr(board, 'pinout_config_path', str(path))
    before = list(fake_lgpio.pwm), list(fake_lgpio.writes)

    with pytest.raises(RuntimeError, match='Invalid pinout configuration'):
        type(instance)()

    assert (fake_lgpio.pwm, fake_lgpio.writes) == before


@pytest.mark.parametrize('reference, devices', [
    ('adc0', {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}}),
    (0, {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}}),
    (True, {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}}),
    ('adc0:4', {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}}),
    ('adc0:-1', {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}}),
    ('adc0:01', {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}}),
    ('adc0:0:1', {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}}),
    (':0', {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}}),
    ('adc0:0', None),
    ('missing:0', {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48'}}),
    ('adc0:0', {'adc0': {'i2c_bus': 2}}),
    ('adc0:0', {'adc0': {'i2c_bus': 2, 'i2c_addr': '0x48', 'channel': 1}}),
])
def test_invalid_adc_reference_fails_before_opening_pins(
    monkeypatch, cpython_board, tmp_path, reference, devices
):
    instance, fake_lgpio = cpython_board
    path = tmp_path / 'invalid-inline.json'
    path.write_text(json.dumps({
        'status_led': {'type': 'pwm', 'gpio': 'GPIO0_A1'},
        'heaters': [{'type': 'pwm', 'gpio': 'GPIO0_A2', 'temp': {'adc': reference}}],
        'adc': devices,
    }))
    monkeypatch.setattr(board, 'pinout_config_path', str(path))
    before = list(fake_lgpio.pwm), list(fake_lgpio.writes)

    with pytest.raises(RuntimeError, match='Invalid pinout configuration.*adc'):
        type(instance)()

    assert (fake_lgpio.pwm, fake_lgpio.writes) == before
