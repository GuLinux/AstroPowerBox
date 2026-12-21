import importlib
import json
import sys
from pathlib import Path

import pytest

import board
import board_compat
from boards.cpython.json_config_storage import JsonConfigStorage


PINOUT_PATH = Path(__file__).resolve().parents[1] / 'config_files' / 'pinout.json'


@pytest.fixture
def simulator_board(monkeypatch, tmp_path):
    original_config_path = JsonConfigStorage.CONFIG_FILE_PATH

    try:
        with monkeypatch.context() as environment:
            environment.setenv('SIMULATOR_GPIO', '1')
            environment.setenv('PINOUT_CONFIG_PATH', str(PINOUT_PATH))
            environment.setattr(JsonConfigStorage, 'CONFIG_FILE_PATH', str(tmp_path / 'config.json'))

            importlib.reload(board_compat)
            board_module = importlib.reload(board)
            import boards.simulator.gpio as simulator_gpio

            def init_gpio(self, pin_name):
                self.pin_name = pin_name
                self.pin_file = str(tmp_path / pin_name)

            environment.setattr(simulator_gpio.GPIO, '__init__', init_gpio)
            yield board_module.Board(), board_module, tmp_path
    finally:
        JsonConfigStorage.CONFIG_FILE_PATH = original_config_path
        importlib.reload(board_compat)
        importlib.reload(board)


def test_simulator_board_publishes_pin_events_for_output_and_button(simulator_board):
    board_instance, _, tmp_path = simulator_board
    events = []
    board_instance.on_pin_update(events.append)

    heater = board_instance.output_pins['heater_0']
    heater.duty = 0.4

    assert (tmp_path / heater.pin_name).read_text() == '0.4'
    assert events[-1]['heater_0']['duty'] == 0.4
    assert events[-1]['heater_0']['on'] is True
    assert 0.0 < events[-1]['heater_0']['temperature'] < 80.0

    board_instance.button_pins['button_0']._trigger_callback(True)
    snapshot = board_instance.pin_status_snapshot()
    button = next(pin for pin in snapshot['pins'] if pin['id'] == 'button_0')

    assert button == {
        'id': 'button_0',
        'role': 'button',
        'kind': 'button',
        'on': True,
    }
    assert events[-1]['button_0'] == {'on': True}


def test_simulator_board_persists_configuration_and_reloads_it(simulator_board):
    board_instance, board_module, tmp_path = simulator_board
    board_instance.config.status_led_duty = 0.25
    board_instance.config.save()

    saved = json.loads((tmp_path / 'config.json').read_text())
    reloaded = board_module.Board()

    assert saved['stLedDuty'] == 0.25
    assert 'pinoutFile' not in saved
    assert reloaded.config.status_led_duty == 0.25
    assert reloaded.pinout_config_file == str(PINOUT_PATH)


def test_simulator_ignores_saved_pinout_and_uses_configured_path(simulator_board, monkeypatch, tmp_path):
    _, board_module, _ = simulator_board
    stale = tmp_path / 'pinout_old.json'
    stale.write_text(json.dumps({'status_led': {'type': 'pwm', 'pin': 'OLD_LED'}}))
    (tmp_path / 'config.json').write_text(json.dumps({'pinoutFile': stale.name, 'stLedDuty': 0.4}))
    configured = tmp_path / 'custom.json'
    configured.write_text(json.dumps({'status_led': {'type': 'pwm', 'pin': 'NEW_LED'}}))
    monkeypatch.setattr(board_module, 'pinout_config_path', str(configured))

    reloaded = board_module.Board()

    assert reloaded.output_pins['status_led'].pin_name == 'NEW_LED'
    assert reloaded.config.status_led_duty == 0.4


@pytest.mark.parametrize('content', [
    None, '{broken', '[]', '{}', '{"status_led": {}}',
    '{"status_led": {"type": "pwm", "pin": "LED"}, "heaters": null}',
    '{"status_led": {"type": "pwm", "pin": "LED"}, "pinout": []}',
])
def test_simulator_fails_for_invalid_configured_pinout(simulator_board, monkeypatch, tmp_path, content):
    _, board_module, _ = simulator_board
    path = tmp_path / 'invalid.json'
    if content is not None:
        path.write_text(content)
    (tmp_path / 'pinout_alternative.json').write_text(json.dumps({
        'status_led': {'type': 'pwm', 'pin': 'OTHER_LED'},
    }))
    monkeypatch.setattr(board_module, 'pinout_config_path', str(path))

    with pytest.raises(RuntimeError, match='pinout') as error:
        board_module.Board()
    assert str(path) in str(error.value)


def test_simulator_board_reports_heater_temperature_inputs(simulator_board):
    board_instance, _, _ = simulator_board

    assert board_instance.has_temperature_sensor('heater_0') is True
    assert board_instance.has_temperature_sensor('heater_1') is True

    snapshot = board_instance.pin_status_snapshot()
    heater_0 = next(pin for pin in snapshot['pins'] if pin['id'] == 'heater_0')
    heater_1 = next(pin for pin in snapshot['pins'] if pin['id'] == 'heater_1')

    assert isinstance(heater_0['temperature'], float)
    assert isinstance(heater_1['temperature'], float)
    assert 0.0 < heater_0['temperature'] < 80.0
    assert 0.0 < heater_1['temperature'] < 80.0


def test_simulator_does_not_initialize_configured_power_monitor(simulator_board, monkeypatch, tmp_path):
    _, board_module, _ = simulator_board
    path = tmp_path / 'with-monitor.json'
    path.write_text(json.dumps({
        'status_led': {'type': 'pwm', 'pin': 'LED'},
        'power_monitor': {'type': 'ina219', 'i2c_bus': 2, 'i2c_addr': '0x40', 'shunt_ohms': 0.04},
    }))
    monkeypatch.setattr(board_module, 'pinout_config_path', str(path))
    monkeypatch.setitem(sys.modules, 'adafruit_extended_bus', None)
    monkeypatch.setitem(sys.modules, 'adafruit_ina219', None)
    assert board_module.Board().power_monitor is None
