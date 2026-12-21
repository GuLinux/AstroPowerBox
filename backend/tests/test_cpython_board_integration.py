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
            def __init__(self, pin_name):
                config = board_compat.gpio._get_pin_config()
                adc_configs.append((config.get_adc_config(pin_name), config.adc_calibration))
                self.value = 2.0

        environment.setattr(board_compat.gpio, 'AnalogInputPin', FakeAnalog)
        instance = board_module.Board()
        assert (4, 11, 1000, 0) in fake_lgpio.pwm
        assert (3, 18, 1000, 0) in fake_lgpio.pwm
        assert set(instance.output_pins) == {'status_led', 'fan', 'heater_0', 'heater_1',
                                             'output_0', 'output_1', 'output_2', 'output_3'}
        assert [(entry['i2c_bus'], entry['channel'], calibration) for entry, calibration in adc_configs] == [
            (2, 0, 1.52), (2, 1, 1.52),
        ]
    importlib.reload(board_compat)
    importlib.reload(board)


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
