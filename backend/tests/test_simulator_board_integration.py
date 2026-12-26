import importlib
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from microdot.test_client import TestClient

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


def test_automatic_heater_regulates_and_fails_off_on_sensor_loss(simulator_board):
    instance, _, _ = simulator_board
    instance._temperature_control_task = SimpleNamespace(done=lambda: False)
    pin_id = 'heater_0'
    pin = instance.output_pins[pin_id]
    sensor = instance.heater_temperature_pins[pin_id]
    temperature = next(pin for pin in instance.pin_status_snapshot()['pins'] if pin['id'] == pin_id)['temperature']
    profile = {
        'mode': 'target_temperature', 'target_temperature': temperature + 2,
        'min_duty': 0.2, 'max_duty': 0.8, 'ramp_offset': 4,
    }

    instance.set_automatic_pwm(pin_id, profile)
    assert pin.duty == pytest.approx(0.5)
    instance.set_pwm_output_startup(pin_id, profile, True)

    sensor.set_simulated_value(0)
    instance.regulate_automatic_pwm()
    assert pin.duty == 0
    assert pin_id not in instance._active_pwm_profiles
    assert instance.config.pwm_output_startup[pin_id]['mode'] == 'target_temperature'


def test_automatic_heater_switches_off_if_control_loop_stops(simulator_board, monkeypatch):
    instance, board_module, _ = simulator_board
    instance._temperature_control_task = SimpleNamespace(done=lambda: False)
    pin_id = 'heater_0'
    temperature = next(pin for pin in instance.pin_status_snapshot()['pins'] if pin['id'] == pin_id)['temperature']
    instance.set_automatic_pwm(pin_id, {
        'mode': 'target_temperature', 'target_temperature': temperature + 2,
        'min_duty': 0.0, 'max_duty': 0.8, 'ramp_offset': 0,
    })

    async def stop_loop(_delay):
        raise RuntimeError('stop test loop')

    monkeypatch.setattr(board_module.asyncio, 'sleep', stop_loop)
    with pytest.raises(RuntimeError, match='stop test loop'):
        asyncio.run(instance._Board__temperature_stream_loop())
    assert instance.output_pins[pin_id].duty == 0
    assert instance._active_pwm_profiles == {}
    with pytest.raises(ValueError, match='running temperature control loop'):
        instance.set_automatic_pwm(pin_id, {'mode': 'target_temperature'})


def test_target_temperature_startup_waits_for_heater_reading(simulator_board, monkeypatch):
    instance, board_module, _ = simulator_board
    instance._temperature_control_task = SimpleNamespace(done=lambda: False)
    pin_id = 'heater_0'
    temperature = next(pin for pin in instance.pin_status_snapshot()['pins'] if pin['id'] == pin_id)['temperature']
    sensor = instance.heater_temperature_pins[pin_id]
    instance.heater_temperature_pins[pin_id] = SimpleNamespace(value=None)
    instance.config.pwm_output_startup = {pin_id: {
        'mode': 'target_temperature', 'target_temperature': temperature + 2,
        'min_duty': 0.0, 'max_duty': 0.8, 'ramp_offset': 0,
    }}
    instance.restore_pwm_outputs_at_startup()
    polls = []

    async def recover_after_first_poll(_delay):
        polls.append(instance.output_pins[pin_id].duty)
        if len(polls) == 2:
            raise RuntimeError('stop test poll')
        instance.heater_temperature_pins[pin_id] = sensor

    monkeypatch.setattr(board_module.asyncio, 'sleep', recover_after_first_poll)
    with pytest.raises(RuntimeError, match='stop test poll'):
        asyncio.run(instance._Board__temperature_stream_loop())

    assert polls == [0, pytest.approx(0.8)]
    assert instance._pending_startup_profiles == {}


def test_dewpoint_startup_waits_for_ambient_then_stops_when_stale(simulator_board, monkeypatch):
    instance, board_module, _ = simulator_board
    instance._temperature_control_task = SimpleNamespace(done=lambda: False)
    pin_id = 'heater_0'
    temperature = next(pin for pin in instance.pin_status_snapshot()['pins'] if pin['id'] == pin_id)['temperature']
    profile = {
        'mode': 'dewpoint', 'dewpoint_offset': 2.0,
        'min_duty': 0.0, 'max_duty': 0.8, 'ramp_offset': 4,
    }
    readings = [None, {'dewpoint': temperature}]

    class Sensor:
        def read(self):
            return readings.pop(0)

    instance.ambient_sensor = Sensor()
    instance.config.pwm_output_startup = {pin_id: profile}
    instance.restore_pwm_outputs_at_startup()
    assert instance.output_pins[pin_id].duty == 0
    assert pin_id in instance._pending_startup_profiles

    async def stop_after_recovery(_delay):
        if readings:
            assert instance.output_pins[pin_id].duty == 0
            assert pin_id in instance._pending_startup_profiles
            return
        raise RuntimeError('stop test poll')

    monkeypatch.setattr(board_module.asyncio, 'sleep', stop_after_recovery)
    with pytest.raises(RuntimeError, match='stop test poll'):
        asyncio.run(instance._Board__ambient_stream_loop())

    assert instance.output_pins[pin_id].duty == pytest.approx(0.4)
    assert instance._pending_startup_profiles == {}
    instance._ambient_updated_at -= 16
    instance.regulate_automatic_pwm()
    assert instance.output_pins[pin_id].duty == 0
    assert pin_id not in instance._active_pwm_profiles


def test_automatic_heater_api_and_event_follow_actual_output(simulator_board, monkeypatch):
    instance, board_module, _ = simulator_board
    instance._temperature_control_task = SimpleNamespace(done=lambda: False)
    monkeypatch.setattr(board_module, 'Board', lambda: instance)
    monkeypatch.delitem(sys.modules, 'main', raising=False)
    main = importlib.import_module('main')
    client = TestClient(main.app)
    temperature = next(pin for pin in instance.pin_status_snapshot()['pins'] if pin['id'] == 'heater_0')['temperature']

    async def verify():
        initial = await client.get('/api/pwmOutputs')
        assert 'target_temperature' in initial.json['pwmOutputs'][0]['supported_modes']
        assert 'dewpoint' not in initial.json['pwmOutputs'][0]['supported_modes']
        queue = main.sse_broadcaster.subscribe()
        response = await client.post('/api/pwmOutput', headers={'Content-Type': 'application/json'}, body=json.dumps({
            'index': 0, 'mode': 'target_temperature', 'max_duty': 0.8,
            'min_duty': 0.2, 'ramp_offset': 4, 'target_temperature': temperature + 2,
            'apply_at_startup': True,
        }))
        assert response.status_code == 200
        output = response.json['pwmOutputs'][0]
        assert output['mode'] == 'target_temperature'
        assert output['duty'] == pytest.approx(0.5)
        assert output['apply_at_startup'] is True
        assert queue.get_nowait()['data']['pwmOutputs'][0]['mode'] == 'target_temperature'

        instance.heater_temperature_pins['heater_0'].set_simulated_value(0)
        instance.regulate_automatic_pwm()
        output = (await client.get('/api/pwmOutputs')).json['pwmOutputs'][0]
        assert output['mode'] == 'off'
        assert output['duty'] == 0
        assert output['startup_profile_unsupported'] is True

    asyncio.run(verify())


def test_control_task_cancellation_turns_off_and_disables_automatic_modes(simulator_board, monkeypatch):
    instance, board_module, _ = simulator_board
    monkeypatch.setattr(board_module, 'Board', lambda: instance)
    monkeypatch.delitem(sys.modules, 'main', raising=False)
    main = importlib.import_module('main')
    client = TestClient(main.app)

    async def no_led():
        pass

    monkeypatch.setattr(instance.status_led, 'start', no_led)

    async def verify():
        await instance.start()
        temperature = instance.pin_states['heater_0']['temperature']
        request = {
            'index': 0, 'mode': 'target_temperature', 'max_duty': 0.8,
            'target_temperature': temperature + 2,
        }
        response = await client.post('/api/pwmOutput', headers={'Content-Type': 'application/json'}, body=json.dumps(request))
        assert response.status_code == 200
        assert instance.output_pins['heater_0'].duty > 0

        task = instance._temperature_control_task
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert instance.output_pins['heater_0'].duty == 0
        response = await client.post('/api/pwmOutput', headers={'Content-Type': 'application/json'}, body=json.dumps(request))
        assert response.status_code == 400
        assert 'running temperature control loop' in response.json['error']
        output = (await client.get('/api/pwmOutputs')).json['pwmOutputs'][0]
        assert output['supported_modes'] == ['off', 'fixed']
        assert output['duty'] == 0

    asyncio.run(verify())


def test_saved_target_temperature_profile_restores_with_running_control_loop(simulator_board, monkeypatch):
    instance, board_module, _ = simulator_board
    temperature = instance.pin_states['heater_0']['temperature']
    profile = {
        'mode': 'target_temperature', 'target_temperature': temperature + 2,
        'min_duty': 0.2, 'max_duty': 0.8, 'ramp_offset': 4,
    }
    instance.set_pwm_output_startup('heater_0', profile, True)
    restored = board_module.Board()

    async def no_led():
        pass

    monkeypatch.setattr(restored.status_led, 'start', no_led)

    async def verify():
        await restored.start()
        assert restored._active_pwm_profiles['heater_0'] == profile
        assert restored.output_pins['heater_0'].duty == pytest.approx(0.5)
        task = restored._temperature_control_task
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert restored.output_pins['heater_0'].duty == 0
        assert restored.config.pwm_output_startup['heater_0'] == profile

    asyncio.run(verify())
