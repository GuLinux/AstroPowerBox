import asyncio
import importlib
import json
import sys
import types

from microdot.test_client import TestClient

from boards.cpython.json_config_storage import JsonConfigStorage
from config import Config


def test_pinout_routes_absent_and_config_responses_exclude_old_selection(monkeypatch, tmp_path):
    config_path = tmp_path / 'config.json'
    config_path.write_text(json.dumps({'pinoutFile': 'pinout_old.json', 'stLedDuty': 0.4}))
    monkeypatch.setattr(JsonConfigStorage, 'CONFIG_FILE_PATH', str(config_path))

    class FakeBoard:
        def __init__(self):
            self.config = Config(JsonConfigStorage())
            self.pinout_config = {'hardware': 'Raspberry Pi'}
            self.wifi_manager = types.SimpleNamespace(
                connect_stations=self._connect_stations,
                get_api_status=self._get_api_status,
            )
            self.output_pins = {}

        def on_pin_update(self, _callback):
            pass

        async def _connect_stations(self):
            pass

        async def _get_api_status(self):
            return {'status': 'Idle', 'essid': 'N/A', 'ip': 'N/A', 'gateway': 'N/A'}

        def set_fan_duty(self, duty):
            self.config.fan_duty = duty

        def has_fan_output(self):
            return True

        def pin_status_snapshot(self):
            return {'pins': []}

        def has_temperature_sensor(self, _pin_id):
            return False

    fake_board_module = types.ModuleType('board')
    fake_board_module.Board = FakeBoard
    monkeypatch.setitem(sys.modules, 'board', fake_board_module)
    monkeypatch.delitem(sys.modules, 'main', raising=False)
    main = importlib.import_module('main')
    monkeypatch.setattr(main, 'git_metadata', lambda: {
        'timestamp': '2026-01-02T03:04:05Z',
        'gitCommit': 'a' * 40,
        'gitDirty': False,
    })
    monkeypatch.setattr(main, 'cpu_max_frequency_mhz', lambda: 1800.0)
    client = TestClient(main.app)

    async def verify():
        for path, method in [
            ('/api/config/pinout', 'get'),
            ('/api/config/pinout', 'post'),
            ('/api/config/pinouts', 'get'),
        ]:
            response = await getattr(client, method)(path)
            assert response.status_code == 404

        config_response = await client.get('/api/config')
        assert config_response.status_code == 200
        assert config_response.json['status'] == 'ok'
        assert config_response.json['accessPoint'] == {'essid': 'AstroPowerBox', 'psk': 'astropowerbox'}
        assert len(config_response.json['stations']) == 5
        assert config_response.json['stations'][0] == {'essid': '', 'psk': ''}
        assert config_response.json['retries'] == 3
        assert config_response.json['reconnectOnDisconnect'] is True
        assert config_response.json['ledDuty'] == 0.4
        assert config_response.json['pdVoltage'] == 0
        assert config_response.json['powerSourceType'] == 'AC'
        assert 'pinoutFile' not in config_response.json

        ap_response = await client.post(
            '/api/config/accessPoint',
            headers={'Content-Type': 'application/json'},
            body='{"essid":"NewAP","psk":"new-secret"}',
        )
        assert ap_response.status_code == 200
        assert ap_response.json['accessPoint'] == {'essid': 'NewAP', 'psk': 'new-secret'}

        station_response = await client.post(
            '/api/config/station',
            headers={'Content-Type': 'application/json'},
            body='{"index":2,"essid":"Home","psk":"station-secret"}',
        )
        assert station_response.status_code == 200
        assert station_response.json['stations'][2] == {'essid': 'Home', 'psk': 'station-secret'}

        remove_response = await client.request(
            'DELETE',
            '/api/config/station',
            headers={'Content-Type': 'application/json'},
            body='{"index":2}',
        )
        assert remove_response.status_code == 200
        assert remove_response.json['stations'][2] == {'essid': '', 'psk': ''}

        delete_ap_response = await client.request('DELETE', '/api/config/accessPoint')
        assert delete_ap_response.status_code == 200
        assert delete_ap_response.json['accessPoint'] == {'essid': '', 'psk': ''}

        invalid_station = await client.post(
            '/api/config/station',
            headers={'Content-Type': 'application/json'},
            body='{"index":9,"essid":"bad","psk":"secret"}',
        )
        assert invalid_station.status_code == 400
        assert invalid_station.json['status'] == 'bad_request'
        invalid_body = await client.post(
            '/api/config/accessPoint',
            headers={'Content-Type': 'application/json'},
            body='[]',
        )
        assert invalid_body.status_code == 400

        station_get = await client.get('/api/config/station')
        assert station_get.status_code == 405

        wifi_status = await client.get('/api/wifi')
        assert wifi_status.status_code == 200
        assert set(wifi_status.json['wifi']) == {'status', 'essid', 'ip', 'gateway'}
        reconnect = await client.post('/api/wifi/connect')
        assert reconnect.status_code == 200
        assert reconnect.json['stations'][2] == {'essid': '', 'psk': ''}

        app_status = await client.get('/api/status')
        assert app_status.status_code == 200
        assert app_status.json['status'] == 'ok'
        assert app_status.json['has_ambient_sensor'] is False
        assert 'uptime' in app_status.json

        history = await client.get('/api/history')
        assert history.status_code == 200
        assert set(history.json) == {'now', 'entries'}
        assert history.json['entries'] == []

        monkeypatch.setattr(main, '_status_event_payload', lambda: {
            'ambient': None,
            'power': {
                'busVoltage': None,
                'current': None,
                'power': None,
                'shuntVoltage': None,
                'charge': None,
            },
            'pwmOutputs': [
                {'active': True, 'duty': 0.4, 'temperature': 12.5},
                {'active': False, 'duty': 0.6},
            ],
            'app': {'uptime': 3.8},
        })
        main._record_history_entry()
        history = await client.get('/api/history')
        assert history.json['entries'] == [{
            'uptime': 3,
            'ambientTemperature': None,
            'ambientHumidity': None,
            'ambientDewpoint': None,
            'pwmOutputs': [
                {'duty': 0.4, 'temperature': 12.5},
                {'duty': 0.0, 'temperature': None},
            ],
            'busVoltage': None,
            'power': None,
            'current': None,
        }]

        for uptime in range(301):
            monkeypatch.setattr(main, '_status_event_payload', lambda uptime=uptime: {
                'ambient': None,
                'power': {'busVoltage': None, 'current': None, 'power': None},
                'pwmOutputs': [],
                'app': {'uptime': uptime},
            })
            main._record_history_entry()
        history = await client.get('/api/history')
        assert len(history.json['entries']) == 300
        assert history.json['entries'][0]['uptime'] == 1
        assert history.json['entries'][-1]['uptime'] == 300

        info = await client.get('/api/info')
        assert info.status_code == 200
        assert info.json['status'] == 'ok'
        assert info.json['esp']['cpuFreqMHz'] is None
        assert info.json['esp']['cpuFreqMaxMHz'] == 1800.0
        assert set(info.json['mem']) == {
            'heapSize', 'freeHeap', 'usedHeap', 'maxAllocHeap',
            'freePsRam', 'psRamSize', 'usedPsRam', 'maxAllocPsRam',
        }
        assert info.json['build'] == {
            'timestamp': '2026-01-02T03:04:05Z', 'environment': 'Raspberry Pi',
            'gitCommit': 'a' * 40, 'gitDirty': False,
        }
        main.board.pinout_config = {}
        assert (await client.get('/api/info')).json['build']['environment'] is None

        for response in [
            await client.post('/api/config/write'),
            await client.post('/api/config/statusLedDuty',
                              headers={'Content-Type': 'application/json'},
                              body='{"duty": 0.3}'),
            await client.post('/api/config/fanDuty',
                              headers={'Content-Type': 'application/json'},
                              body='{"duty": 0.2}'),
        ]:
            assert response.status_code == 200
        assert 'pinoutFile' not in (await client.post('/api/config/write')).json

        duty = await client.post(
            '/api/config/statusLedDuty',
            headers={'Content-Type': 'application/json'},
            body='{"duty": 2}',
        )
        assert duty.status_code == 400
        assert duty.json['status'] == 'bad_request'

        source = await client.post(
            '/api/config/powerSourceType',
            headers={'Content-Type': 'application/json'},
            body='{"powerSourceType":"lipo_3c"}',
        )
        assert source.status_code == 200
        assert source.json == {'status': 'ok', 'powerSourceType': 'lipo_3c'}
        assert (await client.post('/api/config/pdVoltage')).status_code == 404

        assert (await client.get('/api/ambient')).status_code == 500
        assert (await client.get('/api/power')).status_code == 500
        metrics = await client.get('/api/metrics')
        assert metrics.status_code == 200
        assert metrics.headers['Content-Type'].startswith('text/plain')
        assert 'uptime {source=' in metrics.text

        main.logger.warning('visible in the log endpoint')
        logs = await client.get('/api/logs')
        assert logs.status_code == 200
        assert 'visible in the log endpoint' in logs.text

    asyncio.run(verify())
    saved = json.loads(config_path.read_text())
    assert saved['pinoutFile'] == 'pinout_old.json'
    assert saved['stLedDuty'] == 0.3


def test_status_event_uses_arduino_payload_without_fake_measurements(monkeypatch, tmp_path):
    config_path = tmp_path / 'config.json'
    config_path.write_text('{}')
    monkeypatch.setattr(JsonConfigStorage, 'CONFIG_FILE_PATH', str(config_path))

    class FakeBoard:
        def __init__(self):
            self.config = Config(JsonConfigStorage())
            self.output_pins = {}

        def on_pin_update(self, _callback):
            pass

        def pin_status_snapshot(self):
            return {'pins': []}

        def has_temperature_sensor(self, _pin_id):
            return False

    fake_board_module = types.ModuleType('board')
    fake_board_module.Board = FakeBoard
    monkeypatch.setitem(sys.modules, 'board', fake_board_module)
    monkeypatch.delitem(sys.modules, 'main', raising=False)
    main = importlib.import_module('main')

    event = main._status_event_payload()

    assert event['ambient'] is None
    assert event['power'] == {
        'busVoltage': None,
        'current': None,
        'power': None,
        'shuntVoltage': None,
        'charge': None,
    }
    assert event['pwmOutputs'] == []
    assert event['app']['uptime'] >= 0
