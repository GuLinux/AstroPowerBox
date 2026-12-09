import asyncio
import json
from types import SimpleNamespace

from boards.cpython.json_config_storage import JsonConfigStorage
from boards.simulator.wifi_manager import SimulatorWiFiManager
from wifi import WiFi


def test_simulator_connects_to_currently_configured_station(monkeypatch, tmp_path):
    config_path = tmp_path / 'config.json'
    config_path.write_text(json.dumps({
        'stations': [
            {'ssid': 'Removed', 'sim_delay': 0},
            {'ssid': 'Home', 'sim_delay': 0, 'sim_rssi': -30},
        ],
    }))
    monkeypatch.setattr(JsonConfigStorage, 'CONFIG_FILE_PATH', str(config_path))
    config = SimpleNamespace(stations=[WiFi('Home', 'updated-secret')], ap=WiFi('AP', ''))
    manager = SimulatorWiFiManager(config)

    asyncio.run(manager.connect_stations())

    assert manager.scan() == ['Home']
    assert asyncio.run(manager.get_api_status()) == {
        'status': 'Station',
        'essid': 'Home',
        'ip': 'N/A',
        'gateway': 'N/A',
    }


def test_simulator_does_not_scan_stations_that_are_not_configured(monkeypatch, tmp_path):
    config_path = tmp_path / 'config.json'
    config_path.write_text(json.dumps({'stations': [{'ssid': 'OldHome'}]}))
    monkeypatch.setattr(JsonConfigStorage, 'CONFIG_FILE_PATH', str(config_path))
    config = SimpleNamespace(stations=[WiFi('', '')], ap=WiFi('AP', ''))
    manager = SimulatorWiFiManager(config)

    assert manager.scan() == []
