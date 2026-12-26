import asyncio
import importlib
import math
import sys
import types

import pytest
from microdot.test_client import TestClient

from boards.cpython.ambient_sensor import AmbientSensor


CONFIG = {'type': 'sht4x', 'i2c_bus': 2, 'i2c_addr': '0x44'}


@pytest.fixture
def sensor_hardware(monkeypatch):
    state = types.SimpleNamespace(buses=[], sensors=[], fail=False, now=10.0, measurements=(20.0, 50.0))

    class Bus:
        def __init__(self, number):
            self.number = number
            self.closed = False
            state.buses.append(self)

        def deinit(self):
            self.closed = True

    class Sensor:
        def __init__(self, bus, address):
            self.address = address
            state.sensors.append(self)

        @property
        def measurements(self):
            if state.fail:
                raise OSError('disconnected')
            return state.measurements

    monkeypatch.setitem(sys.modules, 'adafruit_extended_bus', types.SimpleNamespace(ExtendedI2C=Bus))
    monkeypatch.setitem(sys.modules, 'adafruit_sht4x', types.SimpleNamespace(SHT4x=Sensor))
    monkeypatch.setattr('boards.cpython.ambient_sensor.time.monotonic', lambda: state.now)
    return state


def test_sht4x_reads_and_calculates_dewpoint(sensor_hardware):
    sensor = AmbientSensor(CONFIG)
    reading = sensor.read()
    assert sensor_hardware.buses[0].number == 2
    assert sensor_hardware.sensors[0].address == 0x44
    assert reading['temperature'] == 20.0
    assert reading['humidity'] == 50.0
    assert reading['dewpoint'] == pytest.approx(9.255, abs=0.01)


def test_sht4x_real_driver_reads_mocked_i2c(monkeypatch):
    from adafruit_sht4x import SHT4x

    buses = []

    class Bus:
        def __init__(self, number):
            self.number = number
            self.addresses = []
            buses.append(self)

        def try_lock(self):
            return True

        def unlock(self):
            pass

        def writeto(self, address, _data, **_kwargs):
            self.addresses.append(address)

        def readfrom_into(self, address, result, *, start=0, end=None):
            self.addresses.append(address)
            temperature = b'\x66\x66'
            humidity = b'\x73\x00'
            data = temperature + bytes([SHT4x._crc8(temperature)]) + humidity + bytes([SHT4x._crc8(humidity)])
            result[start:end] = data

        def deinit(self):
            pass

    monkeypatch.setitem(sys.modules, 'adafruit_extended_bus', types.SimpleNamespace(ExtendedI2C=Bus))
    reading = AmbientSensor(CONFIG).read()

    assert reading['temperature'] == pytest.approx(25.0)
    assert reading['humidity'] == pytest.approx(-6 + 125 * int.from_bytes(b'\x73\x00', 'big') / 65535)
    assert buses[0].number == 2
    assert set(buses[0].addresses) == {0x44}


def test_sht31_real_driver_reads_mocked_i2c(monkeypatch):
    from adafruit_sht31d import _crc

    temperature, humidity = b'\x66\x66', b'\x80\x00'

    class Bus:
        def __init__(self, number):
            pass

        def try_lock(self):
            return True

        def unlock(self):
            pass

        def writeto(self, address, _data, **_kwargs):
            assert address == 0x44

        def readfrom_into(self, address, result, *, start=0, end=None):
            data = temperature + bytes([_crc(temperature)]) + humidity + bytes([_crc(humidity)])
            result[start:end] = data[:len(result[start:end])]

        def deinit(self):
            pass

    monkeypatch.setitem(sys.modules, 'adafruit_extended_bus', types.SimpleNamespace(ExtendedI2C=Bus))
    reading = AmbientSensor({**CONFIG, 'type': 'sht31'}).read()

    assert reading['temperature'] == pytest.approx(25.0)
    assert reading['humidity'] == pytest.approx(50.0, abs=0.01)


def test_sht4x_failure_clears_reading_and_retries(sensor_hardware):
    sensor = AmbientSensor(CONFIG)
    assert sensor.read() is not None
    sensor_hardware.now += 5
    sensor_hardware.fail = True
    assert sensor.read() is None
    assert sensor_hardware.buses[0].closed
    sensor_hardware.fail = False
    assert sensor.read() is None
    sensor_hardware.now += 5
    assert sensor.read() is not None


@pytest.mark.parametrize('measurements', [(math.nan, 40), (20, 101), (20, -1)])
def test_sht4x_rejects_invalid_measurements(sensor_hardware, measurements):
    sensor_hardware.measurements = measurements
    assert AmbientSensor(CONFIG).read() is None


def test_sht4x_zero_humidity_has_no_dewpoint(sensor_hardware):
    sensor_hardware.measurements = (20, 0)
    assert AmbientSensor(CONFIG).read()['dewpoint'] is None


@pytest.mark.parametrize('updates', [
    {'type': 'other'}, {'i2c_bus': -1}, {'i2c_bus': True}, {'i2c_addr': 'bad'},
    {'i2c_addr': 0x80}, {'type': 'sht31', 'i2c_addr': 0x46},
])
def test_invalid_ambient_sensor_configuration_is_rejected(updates):
    with pytest.raises(ValueError, match='ambient_sensor'):
        AmbientSensor({**CONFIG, **updates})


def test_ambient_api_status_events_and_history(monkeypatch, sensor_hardware):
    class FakeBoard:
        def __init__(self):
            self.ambient_reading = AmbientSensor(CONFIG).read()
            self.config = types.SimpleNamespace(pd_voltage=0)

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
        response = await client.get('/api/ambient')
        assert response.status_code == 200
        assert response.json['temperature'] == 20.0
        assert (await client.get('/api/status')).json['has_ambient_sensor'] is True
        status = main._status_event_payload()
        assert status['ambient'] == response.json
        main._record_history_entry(status)
        assert (await client.get('/api/history')).json['entries'][0]['ambientHumidity'] == 50.0
        main.board.ambient_reading = None
        assert (await client.get('/api/ambient')).status_code == 500
        assert (await client.get('/api/status')).json['has_ambient_sensor'] is False
        assert main._status_event_payload()['ambient'] is None

    asyncio.run(verify())
