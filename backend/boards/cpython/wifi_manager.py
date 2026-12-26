import asyncio
import logging

import protocols.wifi_manager
from protocols.config import Config
from boards.cpython.net.networkmanager import NetworkManager

logger = logging.getLogger(__name__)

# Recovery passes to skip at most after repeatedly failing to leave AP mode (5 minutes at 30 s)
_MAX_SKIPPED_RECOVERIES = 9


class WiFiManager(protocols.wifi_manager.WiFiManager):
    def __init__(self, config: Config):
        super().__init__(config)
        self.config = config
        self.network_manager = NetworkManager()
        self._prefix = 'apb-'
        self._lock = asyncio.Lock()
        self._failed_recoveries = 0
        self._skipped_recoveries = 0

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
        async with self._lock:
            self._failed_recoveries = self._skipped_recoveries = 0
            await self._connect_stations(connect_ap_on_failure)

    async def recover(self):
        """Reconnect a dropped station, or leave AP mode once a known network is back."""
        if self._lock.locked():
            return
        async with self._lock:
            configured = {station.ssid for station in self.config.stations if station.ssid}
            if not configured:
                return
            device = await self.network_manager.get_wifi_device(self.config.wlan_interface)
            if not device:
                return

            state = await self.network_manager.get_device_status(device)
            if state in (NetworkManager.DeviceState.DISCONNECTED, NetworkManager.DeviceState.FAILED):
                logger.info('WiFi is disconnected, reconnecting')
                await self._connect_stations()
                return
            if (state != NetworkManager.DeviceState.ACTIVATED
                    or await self.network_manager.get_active_connection_name(device) != f'{self._prefix}ap'):
                self._failed_recoveries = self._skipped_recoveries = 0
                return

            if self._skipped_recoveries:
                self._skipped_recoveries -= 1
                return
            # Connecting drops AP clients, so only try when a configured network is visible
            if not configured & await self.network_manager.scan_ssids(device):
                return
            logger.info('Configured WiFi network found, leaving AP mode')
            await self._connect_stations()
            if (await self.get_api_status())['status'] == 'Station':
                self._failed_recoveries = 0
            else:
                self._failed_recoveries += 1
                self._skipped_recoveries = min(2 ** self._failed_recoveries - 1, _MAX_SKIPPED_RECOVERIES)

    async def _connect_stations(self, connect_ap_on_failure: bool = True):
        stations = [station for station in self.config.stations if station.ssid]
        device = await self.network_manager.get_wifi_device(self.config.wlan_interface)
        if not device:
            logger.warning('No WiFi device found, skipping station connection')
            if connect_ap_on_failure:
                await self.start_ap()
            return

        if not stations:
            logger.info('No stations configured, starting AP mode')
            if connect_ap_on_failure:
                await self.start_ap()
            return

        # If currently connected to AP, disconnect it first
        current_connection = await self.network_manager.get_active_connection_name(device)
        if current_connection == f'{self._prefix}ap':
            logger.info('Currently connected to AP, disconnecting to try stations...')
            await self.network_manager.disconnect_device(device)

        self.on_connecting()
        if not await self.network_manager.apply_wifi_config(device, self.config.ap, stations, self._prefix):
            logger.warning('Failed to apply WiFi configuration')
            if connect_ap_on_failure:
                await self.start_ap()
            return

        logger.info('Connecting to best available WiFi station...')
        if await self.network_manager.connect_device(device):
            connection_name = await self.network_manager.get_active_connection_name(device)
            ssid = connection_name.removeprefix(self._prefix) if connection_name and connection_name.startswith(self._prefix) else 'unknown'
            logger.info('Connected to station: %s', ssid)
            self.on_station_connected(ssid)
            return

        logger.warning('Failed to connect to any station')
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
        logger.info('Starting AP with SSID: %s, connection name: %s', self.config.ap.ssid, ap_connection_name)
        if not await self.network_manager.connect_station(ap_connection_name, device):
            raise RuntimeError(f'Failed to start AP connection: {ap_connection_name}')
        logger.info('AP started')
        self.on_ap_started(self.config.ap.ssid)
