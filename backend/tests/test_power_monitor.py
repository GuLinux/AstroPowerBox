import asyncio
import importlib
import sys
import types

import pytest
from microdot.test_client import TestClient

from boards.cpython.power_monitor import PowerMonitor, estimate_charge


CONFIG = {'type': 'ina219', 'i2c_bus': 2, 'i2c_addr': '0x40', 'shunt_ohms': 0.04}


@pytest.fixture
def sensor_hardware(monkeypatch):
    state = types.SimpleNamespace(buses=[], sensors=[], fail_init=False, fail_read=False, now=10.0)

    class Bus:
        def __init__(self, number):
            self.number = number
            self.closed = False
            state.buses.append(self)

        def deinit(self):
            self.closed = True

    class Sensor:
        def __init__(self, bus, addr):
            if state.fail_init:
                raise OSError('not present')
            self.bus = bus
            self.address = addr
            self.voltage = 12.0
            self.shunt = 0.08
            state.sensors.append(self)

        @property
        def bus_voltage(self):
            if state.fail_read:
                raise OSError('disconnected')
            return self.voltage

        @property
        def shunt_voltage(self):
            return self.shunt

    monkeypatch.setitem(sys.modules, 'adafruit_extended_bus', types.SimpleNamespace(ExtendedI2C=Bus))
    monkeypatch.setitem(sys.modules, 'adafruit_ina219', types.SimpleNamespace(INA219=Sensor))
    monkeypatch.setattr('boards.cpython.power_monitor.time.monotonic', lambda: state.now)
    return state


def test_ina219_reads_configured_bus_and_calculates_units(sensor_hardware):
    monitor = PowerMonitor(CONFIG)
    assert sensor_hardware.buses == []
    reading = monitor.read()
    assert sensor_hardware.buses[0].number == 2
    assert sensor_hardware.sensors[0].address == 0x40
    assert reading == {
        'busVoltage': 12.0,
        'current': 2.0,
        'power': 24.0,
        'shuntVoltage': 0.08,
        'charge': None,
    }

    sensor_hardware.sensors[0].shunt = -0.04
    assert monitor.read() == reading
    sensor_hardware.now += 1
    assert monitor.read()['current'] == -1.0
    assert monitor.read()['power'] == -12.0
    assert len(sensor_hardware.buses) == 1

    sensor_hardware.sensors[0].shunt = 0.32
    sensor_hardware.now += 1
    assert monitor.read()['current'] is None
    assert monitor.read()['power'] is None


def test_ina219_uses_configured_shunt_and_address(sensor_hardware):
    monitor = PowerMonitor({**CONFIG, 'i2c_addr': 0x41, 'shunt_ohms': 0.1})
    reading = monitor.read()
    assert sensor_hardware.sensors[0].address == 0x41
    assert reading['current'] == pytest.approx(0.8)
    assert reading['power'] == pytest.approx(9.6)


def test_ina219_real_driver_reads_mocked_registers(monkeypatch):
    buses = []

    class RegisterBus:
        def __init__(self, number):
            self.number = number
            self.registers = {0: 0, 1: 8000, 2: 3000 << 3}
            self.addresses = []
            buses.append(self)

        def try_lock(self):
            return True

        def unlock(self):
            pass

        def writeto(self, address, data, *, start=0, end=None):
            self.addresses.append(address)
            data = bytes(data[start:end])
            if len(data) == 3:
                self.registers[data[0]] = int.from_bytes(data[1:], 'big')

        def writeto_then_readfrom(self, address, data, result, **kwargs):
            self.addresses.append(address)
            register = data[kwargs.get('out_start', 0)]
            start = kwargs.get('in_start', 0)
            end = kwargs.get('in_end', len(result))
            result[start:end] = self.registers.get(register, 0).to_bytes(end - start, 'big')

        def deinit(self):
            pass

    monkeypatch.setitem(sys.modules, 'adafruit_extended_bus', types.SimpleNamespace(ExtendedI2C=RegisterBus))
    monitor = PowerMonitor(CONFIG)
    reading = monitor.read()

    assert reading is not None
    assert reading['busVoltage'] == pytest.approx(12.0)
    assert reading['shuntVoltage'] == pytest.approx(0.08)
    assert reading['current'] == pytest.approx(2.0)
    assert reading['power'] == pytest.approx(24.0)
    assert buses[0].number == 2
    assert set(buses[0].addresses) == {0x40}
    assert (buses[0].registers[0] >> 11) & 3 == 3


@pytest.mark.parametrize('failure', ['init', 'read'])
def test_ina219_closes_and_retries_after_hardware_failure(sensor_hardware, failure):
    monitor = PowerMonitor(CONFIG)
    setattr(sensor_hardware, f'fail_{failure}', True)
    assert monitor.read() is None
    assert sensor_hardware.buses[0].closed
    setattr(sensor_hardware, f'fail_{failure}', False)
    assert monitor.read() is None
    assert len(sensor_hardware.buses) == 1
    sensor_hardware.now += 5
    assert monitor.read()['current'] == 2.0
    assert len(sensor_hardware.buses) == 2


@pytest.mark.parametrize('error', [ValueError('No I2C device at address: 0x40'), OSError(121, 'Remote I/O error')])
def test_missing_device_logs_one_line_without_traceback_until_it_returns(sensor_hardware, monkeypatch, caplog, error):
    caplog.set_level('INFO')
    monitor = PowerMonitor(CONFIG)
    working = sys.modules['adafruit_ina219'].INA219

    def missing(*_args, **_kwargs):
        raise error

    def read_later():
        sensor_hardware.now += 5
        monitor.read()

    sys.modules['adafruit_ina219'].INA219 = missing
    read_later()
    read_later()
    assert [record.getMessage() for record in caplog.records] == [
        'Device INA219 not found at address 0x40 on I2C bus 2']
    assert caplog.records[0].exc_info is None

    sys.modules['adafruit_ina219'].INA219 = working
    read_later()
    assert 'responding again' in caplog.records[-1].getMessage()
    sensor_hardware.fail_read = True
    read_later()
    assert caplog.records[-1].getMessage().startswith('INA219 read failed')
    assert len(caplog.records) == 3


@pytest.mark.parametrize('updates', [
    {'type': 'other'}, {'i2c_bus': -1}, {'i2c_bus': True}, {'i2c_addr': 'bad'},
    {'i2c_addr': 0x80}, {'shunt_ohms': 0}, {'shunt_ohms': 'nan'}, {'shunt_ohms': True},
])
def test_invalid_monitor_configuration_is_rejected(updates):
    with pytest.raises(ValueError, match='power_monitor'):
        PowerMonitor({**CONFIG, **updates})


@pytest.mark.parametrize(('source', 'voltage', 'charge'), [
    ('AC', 5.0, 100.0),
    ('lipo_3c', 12.9, 95.0),
    ('lipo_3c', 11.55, 50.0),
    ('lipo_3c', 9.0, 0.0),
])
def test_charge_estimation(source, voltage, charge):
    assert estimate_charge(source, voltage) == pytest.approx(charge)


def test_history_is_sampled_less_often_than_status_events(monkeypatch):
    fake_board_module = types.ModuleType('board')
    fake_board_module.Board = lambda: types.SimpleNamespace(on_pin_update=lambda _callback: None)
    monkeypatch.setitem(sys.modules, 'board', fake_board_module)
    monkeypatch.delitem(sys.modules, 'main', raising=False)
    main = importlib.import_module('main')
    clock = types.SimpleNamespace(now=100.0)
    published, recorded = [], []

    async def sleep(seconds):
        clock.now += seconds
        if len(published) == 25:
            raise asyncio.CancelledError

    monkeypatch.setattr(main, 'time', types.SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(main, 'asyncio', types.SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(main, '_status_event_payload', lambda: {})
    monkeypatch.setattr(main, '_record_history_entry', lambda _status: recorded.append(clock.now))
    monkeypatch.setattr(main.sse_broadcaster, 'publish', lambda *args: published.append(args))

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._publish_status_events())

    assert recorded == [100.0, 110.0, 120.0]


def test_power_endpoint_status_events_and_history(monkeypatch, sensor_hardware):
    class FakeBoard:
        def __init__(self):
            self.power_monitor = PowerMonitor(CONFIG)
            self.config = types.SimpleNamespace(pd_voltage=0, power_source_type='lipo_3c')

        def on_pin_update(self, callback):
            self.callback = callback

        def pin_status_snapshot(self):
            return {'pins': []}

    fake_board_module = types.ModuleType('board')
    fake_board_module.Board = FakeBoard
    monkeypatch.setitem(sys.modules, 'board', fake_board_module)
    monkeypatch.delitem(sys.modules, 'main', raising=False)
    main = importlib.import_module('main')
    client = TestClient(main.app)

    async def verify():
        response = await client.get('/api/power')
        assert response.status_code == 200
        assert response.json['current'] == 2.0
        assert response.json['charge'] == estimate_charge('lipo_3c', 12.0)
        assert main.board.power_monitor.read()['charge'] is None  # cached reading is not mutated
        assert (await client.get('/api/status')).json['has_power_monitor'] is True
        queue = main.sse_broadcaster.subscribe()
        main.board.callback({})
        event = queue.get_nowait()
        assert event['event'] == 'status'
        assert event['data']['power'] == response.json
        main._record_history_entry(event['data'])
        entry = (await client.get('/api/history')).json['entries'][0]
        assert (entry['busVoltage'], entry['current'], entry['power']) == (12.0, 2.0, 24.0)

        sensor_hardware.now += 1
        sensor_hardware.fail_read = True
        assert (await client.get('/api/power')).status_code == 500
        assert (await client.get('/api/status')).json['has_power_monitor'] is False
        assert all(value is None for value in main._status_event_payload()['power'].values())

    asyncio.run(verify())
