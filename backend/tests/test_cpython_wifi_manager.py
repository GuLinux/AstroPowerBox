import asyncio
from types import SimpleNamespace

import pytest

from boards.cpython.net.networkmanager import NetworkManager
from boards.cpython.wifi_manager import WiFiManager
from wifi import WiFi


class _NetworkManager:
    def __init__(
        self,
        device='wlan0',
        apply_result=True,
        connect_result=True,
        active_connection='apb-Home',
        active_connections=None,
        device_state=NetworkManager.DeviceState.ACTIVATED,
        ip_details=('192.168.1.5', '192.168.1.1'),
        visible_ssids=(),
    ):
        self.visible_ssids = set(visible_ssids)
        self.device = device
        self.apply_result = apply_result
        self.connect_result = connect_result
        self.active_connection = active_connection
        self.active_connections = active_connections or []
        self.device_state = device_state
        self.ip_details = ip_details
        self.calls = []

    async def get_wifi_device(self, preferred_device=None):
        self.calls.append(('get_wifi_device', preferred_device))
        return self.device

    async def get_active_connection_name(self, device):
        self.calls.append(('get_active_connection_name', device))
        if self.active_connections:
            return self.active_connections.pop(0)
        return self.active_connection

    async def get_device_status(self, device):
        return self.device_state

    async def get_ipv4_details(self, device):
        return self.ip_details

    async def disconnect_device(self, device):
        self.calls.append(('disconnect_device', device))
        return True

    async def apply_wifi_config(self, device, ap, stations, prefix):
        self.calls.append(('apply_wifi_config', device, ap, stations, prefix))
        return self.apply_result

    async def scan_ssids(self, device):
        self.calls.append(('scan_ssids', device))
        return self.visible_ssids

    async def connect_device(self, device):
        self.calls.append(('connect_device', device))
        return self.connect_result

    async def connect_station(self, connection_name, device):
        self.calls.append(('connect_station', connection_name, device))
        return self.connect_result


def _new_manager(stations=None):
    config = SimpleNamespace(
        ap=WiFi('AstroPowerBox', 'secret'),
        stations=stations if stations is not None else [WiFi('Home', 'station-secret')],
        wlan_interface='',
    )
    manager = WiFiManager(config)
    return manager, config


def test_connect_stations_starts_ap_when_no_device():
    manager, _ = _new_manager()
    manager.network_manager = _NetworkManager(device=None)
    ap_starts = []

    async def start_ap():
        ap_starts.append(True)

    manager.start_ap = start_ap

    asyncio.run(manager.connect_stations())

    assert ap_starts == [True]


def test_connect_stations_replaces_active_ap_and_reports_station_connection():
    manager, _ = _new_manager()
    network_manager = _NetworkManager(active_connections=['apb-ap', 'apb-Home'])
    manager.network_manager = network_manager
    connecting = []
    connected = []
    manager.on_connecting = lambda: connecting.append(True)
    manager.on_station_connected = connected.append

    asyncio.run(manager.connect_stations())

    assert ('disconnect_device', 'wlan0') in network_manager.calls
    assert ('connect_device', 'wlan0') in network_manager.calls
    assert connecting == [True]
    assert connected == ['Home']


def test_connect_stations_starts_ap_when_wifi_configuration_fails():
    manager, _ = _new_manager()
    manager.network_manager = _NetworkManager(active_connection=None, apply_result=False)
    ap_starts = []

    async def start_ap():
        ap_starts.append(True)

    manager.start_ap = start_ap

    asyncio.run(manager.connect_stations())

    assert ap_starts == [True]


def test_start_ap_connects_and_reports_configured_ssid():
    manager, config = _new_manager()
    network_manager = _NetworkManager()
    manager.network_manager = network_manager
    started = []
    manager.on_ap_started = started.append

    asyncio.run(manager.start_ap())

    assert ('connect_station', 'apb-ap', 'wlan0') in network_manager.calls
    assert started == [config.ap.ssid]


def test_get_api_status_reports_active_station_and_address():
    manager, _ = _new_manager()
    manager.network_manager = _NetworkManager(active_connection='apb-Home')

    assert asyncio.run(manager.get_api_status()) == {
        'status': 'Station',
        'essid': 'Home',
        'ip': '192.168.1.5',
        'gateway': '192.168.1.1',
    }


def test_get_api_status_reports_access_point():
    manager, config = _new_manager()
    manager.network_manager = _NetworkManager(active_connection='apb-ap')

    status = asyncio.run(manager.get_api_status())

    assert status['status'] == 'AccessPoint'
    assert status['essid'] == config.ap.ssid


def test_connect_stations_ignores_empty_station_slots():
    manager, config = _new_manager([WiFi('', ''), WiFi('Home', 'secret'), WiFi('', '')])
    network_manager = _NetworkManager(active_connections=[None, 'apb-Home'])
    manager.network_manager = network_manager

    asyncio.run(manager.connect_stations())

    configured_stations = next(call[3] for call in network_manager.calls if call[0] == 'apply_wifi_config')
    assert [station.ssid for station in configured_stations] == ['Home']


def _connect_attempts(network_manager):
    return sum(call[0] == 'connect_device' for call in network_manager.calls)


@pytest.mark.parametrize(('options', 'attempts'), [
    ({'device_state': NetworkManager.DeviceState.DISCONNECTED}, 1),
    ({'device_state': NetworkManager.DeviceState.FAILED}, 1),
    ({'device_state': NetworkManager.DeviceState.CONFIG}, 0),
    ({'active_connection': 'apb-Home'}, 0),
    ({'active_connection': 'someone-elses-connection'}, 0),
    ({'active_connection': 'apb-ap', 'visible_ssids': ['Neighbour']}, 0),
    ({'active_connection': 'apb-ap', 'visible_ssids': ['Home']}, 1),
])
def test_recover_only_reconnects_when_it_is_safe_to(options, attempts):
    manager, _ = _new_manager()
    manager.network_manager = _NetworkManager(**options)

    asyncio.run(manager.recover())

    assert _connect_attempts(manager.network_manager) == attempts


def test_recover_backs_off_after_failing_to_leave_ap_mode():
    manager, _ = _new_manager()
    manager.network_manager = _NetworkManager(
        active_connection='apb-ap', visible_ssids=['Home'], connect_result=False,
    )

    async def start_ap():
        pass

    manager.start_ap = start_ap

    async def recover(times):
        for _ in range(times):
            await manager.recover()
        return _connect_attempts(manager.network_manager)

    assert asyncio.run(recover(2)) == 1  # first attempt, then one skipped pass
    assert asyncio.run(recover(3)) == 2  # second attempt, followed by a longer pause
    assert asyncio.run(recover(100)) <= 2 + 100 // 10 + 1
    before = _connect_attempts(manager.network_manager)
    asyncio.run(manager.connect_stations())  # an explicit reconnect is never delayed
    assert _connect_attempts(manager.network_manager) == before + 1
    assert asyncio.run(recover(1)) == before + 2


def test_recover_does_not_overlap_an_explicit_reconnect():
    manager, _ = _new_manager()
    manager.network_manager = _NetworkManager(device_state=NetworkManager.DeviceState.DISCONNECTED)

    async def scenario():
        async with manager._lock:
            await manager.recover()

    asyncio.run(scenario())

    assert manager.network_manager.calls == []
