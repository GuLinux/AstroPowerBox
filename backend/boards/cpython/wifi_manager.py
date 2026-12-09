import protocols.wifi_manager
from protocols.config import Config
from boards.cpython.net.networkmanager import NetworkManager


class WiFiManager(protocols.wifi_manager.WiFiManager):
    def __init__(self, config: Config):
        super().__init__(config)
        self.config = config
        self.network_manager = NetworkManager()
        self._prefix = 'apb-'

    async def get_api_status(self) -> dict:
        device = await self.network_manager.get_wifi_device(self.config.wlan_interface)
        if not device:
            return {'status': 'Idle', 'essid': 'N/A', 'ip': 'N/A', 'gateway': 'N/A'}

        device_state = await self.network_manager.get_device_status(device)
        if device_state == NetworkManager.DeviceState.ACTIVATED:
            connection = await self.network_manager.get_active_connection_name(device)
            if connection == f'{self._prefix}ap':
                status = 'AccessPoint'
                essid = self.config.ap.ssid
            elif connection and connection.startswith(self._prefix):
                status = 'Station'
                essid = connection.removeprefix(self._prefix)
            else:
                status = 'Idle'
                essid = 'N/A'
            ip, gateway = await self.network_manager.get_ipv4_details(device)
            return {'status': status, 'essid': essid, 'ip': ip, 'gateway': gateway}

        if device_state in (
            NetworkManager.DeviceState.PREPARE,
            NetworkManager.DeviceState.CONFIG,
            NetworkManager.DeviceState.NEED_AUTH,
            NetworkManager.DeviceState.IP_CONFIG,
        ):
            status = 'Connecting'
        elif device_state == NetworkManager.DeviceState.FAILED:
            status = 'Error'
        else:
            status = 'Idle'
        return {'status': status, 'essid': 'N/A', 'ip': 'N/A', 'gateway': 'N/A'}

    async def connect_stations(self, connect_ap_on_failure: bool = True):
        stations = [station for station in self.config.stations if station.ssid]
        device = await self.network_manager.get_wifi_device(self.config.wlan_interface)
        if not device:
            print('No WiFi device found, skipping station connection')
            if connect_ap_on_failure:
                await self.start_ap()
            return

        if not stations:
            print('No stations configured, starting AP mode')
            if connect_ap_on_failure:
                await self.start_ap()
            return

        # If currently connected to AP, disconnect it first
        current_connection = await self.network_manager.get_active_connection_name(device)
        if current_connection == f'{self._prefix}ap':
            print(f'Currently connected to AP, disconnecting to try stations...')
            await self.network_manager.disconnect_device(device)

        self.on_connecting()
        if not await self.network_manager.apply_wifi_config(device, self.config.ap, stations, self._prefix):
            print('Failed to apply WiFi configuration')
            if connect_ap_on_failure:
                await self.start_ap()
            return

        print('Connecting to best available WiFi station...')
        if await self.network_manager.connect_device(device):
            connection_name = await self.network_manager.get_active_connection_name(device)
            ssid = connection_name.removeprefix(self._prefix) if connection_name and connection_name.startswith(self._prefix) else 'unknown'
            print(f'Connected to station: {ssid}')
            self.on_station_connected(ssid)
            return

        print('Failed to connect to any station')
        if connect_ap_on_failure:
            await self.start_ap()

    async def start_ap(self):
        device = await self.network_manager.get_wifi_device(self.config.wlan_interface)
        if not device:
            raise RuntimeError('No WiFi device found, cannot start AP mode')

        stations = [station for station in self.config.stations if station.ssid]
        if not await self.network_manager.apply_wifi_config(device, self.config.ap, stations, self._prefix):
            raise RuntimeError('Failed to apply WiFi configuration')
        
        ap_connection_name = f'{self._prefix}ap'
        print(f'Starting AP with SSID: {self.config.ap.ssid}, connection name: {ap_connection_name}')
        if not await self.network_manager.connect_station(ap_connection_name, device):
            raise RuntimeError(f'Failed to start AP connection: {ap_connection_name}')
        print('AP started')
        self.on_ap_started(self.config.ap.ssid)
