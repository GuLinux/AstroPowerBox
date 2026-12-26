import asyncio
import logging
import re
from enum import Enum

logger = logging.getLogger(__name__)

_SECRET_ARGUMENTS = ('wifi-sec.psk',)


class NetworkManager:
    class DeviceState(Enum):
        UNKNOWN = (0, "the device's state is unknown")
        UNMANAGED = (10, "the device is not managed by NetworkManager")
        UNAVAILABLE = (20, "the device is unavailable")
        DISCONNECTED = (30, "the device is disconnected")
        PREPARE = (40, "the device is preparing to connect")
        CONFIG = (50, "the device is configuring the connection")
        NEED_AUTH = (60, "the device needs authentication to connect")
        IP_CONFIG = (70, "the device is obtaining an IP address")
        ACTIVATED = (100, "the device is connected and has an IP address")
        DEACTIVATING = (110, "the device is disconnecting")
        FAILED = (120, "the device failed to connect")

        @property
        def code(self) -> int:
            return self.value[0]

        @property
        def description(self) -> str:
            return self.value[1]

    async def get_wifi_device(self, preferred_device: str | None = None) -> str | None:
        devices = await self._run_nmcli_fields(('DEVICE', 'TYPE'), 'device')
        if preferred_device:
            if any(device['DEVICE'] == preferred_device for device in devices):
                return preferred_device
            logger.warning('Configured WLAN interface %r not found, falling back to auto-detection', preferred_device)
        # nmcli does not guarantee a stable device order, so sort to consistently prefer wlan0-style names.
        wifi_devices = sorted(device['DEVICE'] for device in devices if device['TYPE'] == 'wifi')
        return wifi_devices[0] if wifi_devices else None

    async def connect_station(self, connection_name: str, device: str | None = None) -> bool:
        arguments = ['connection', 'up', connection_name]
        if device:
            arguments.extend(['ifname', device])
        try:
            await self._run_nmcli(*arguments)
        except RuntimeError as error:
            logger.warning(error)
            return False
        if not device:
            return True
        return await self.wait_for_device_state(device, self.DeviceState.ACTIVATED)

    async def connect_device(self, device: str) -> bool:
        try:
            await self._run_nmcli('device', 'connect', device)
        except RuntimeError as error:
            logger.warning(error)
            return False
        return await self.wait_for_device_state(device, self.DeviceState.ACTIVATED)

    async def disconnect_device(self, device: str) -> bool:
        try:
            await self._run_nmcli('device', 'disconnect', device)
            return True
        except RuntimeError as error:
            logger.warning(error)
            return False

    async def get_active_connection_name(self, device: str) -> str | None:
        result = await self._run_nmcli_fields(('GENERAL.CONNECTION',), 'device', 'show', device)
        if not result:
            return None
        return result[0].get('GENERAL.CONNECTION') or None

    async def start_ap(self, connection_name: str, device: str | None = None) -> bool:
        return await self.connect_station(connection_name, device)

    async def wait_for_device_state(
        self,
        device: str,
        expected_state: DeviceState,
        attempts: int = 30,
        delay: float = 1,
    ) -> bool:
        for _ in range(attempts):
            status = await self.get_device_status(device)
            logger.debug('Device %s status: %s', device, status.description)
            if status == expected_state:
                return True
            if status in (self.DeviceState.FAILED, self.DeviceState.UNAVAILABLE):
                return False
            await asyncio.sleep(delay)
        return False

    async def get_device_status(self, device: str) -> DeviceState:
        status = await self._run_nmcli_fields(('GENERAL.STATE',), 'device', 'show', device)
        if not status:
            raise RuntimeError(f'No status found for device {device}')
        status_code = int(status[0]['GENERAL.STATE'].split(' ')[0])
        state = next((state for state in self.DeviceState if state.code == status_code), None)
        if not state:
            raise RuntimeError(f'Unknown NetworkManager device state: {status_code}')
        return state

    async def get_ipv4_details(self, device: str) -> tuple[str, str]:
        details = await self._run_nmcli_fields(
            ('IP4.ADDRESS[1]', 'IP4.GATEWAY'),
            'device',
            'show',
            device,
        )
        if not details:
            return 'N/A', 'N/A'
        address = details[0].get('IP4.ADDRESS[1]', '')
        gateway = details[0].get('IP4.GATEWAY', '')
        return address.split('/')[0] or 'N/A', gateway or 'N/A'

    async def wait_until_ready(self, attempts: int = 30, delay: float = 1.0) -> bool:
        for _ in range(attempts):
            try:
                await self._run_nmcli('general', 'status')
                return True
            except RuntimeError:
                await asyncio.sleep(delay)
        return False

    async def list_connections(self, prefix: str | None = None) -> list[str]:
        connections = await self._run_nmcli_fields(('NAME',), 'connection', 'show')
        names = [conn['NAME'] for conn in connections]
        if prefix:
            names = [name for name in names if name.startswith(prefix)]
        return names

    async def delete_connection(self, connection_name: str) -> bool:
        try:
            await self._run_nmcli('connection', 'delete', connection_name)
            return True
        except RuntimeError as error:
            logger.warning('Failed to delete connection %s: %s', connection_name, error)
            return False

    async def add_or_update_connection(
        self,
        connection_name: str,
        ssid: str,
        psk: str | None = None,
        mode: str | None = None,
        priority: int = 0,
        device: str | None = None,
        ipv4_method: str | None = None,
        ipv6_disabled: bool = False,
    ) -> bool:
        # Check if connection exists
        try:
            await self._run_nmcli('connection', 'show', connection_name)
            # Connection exists, delete and recreate
            await self.delete_connection(connection_name)
        except RuntimeError:
            # Connection doesn't exist, proceed to create
            pass

        args = ['connection', 'add', 'type', 'wifi', 'con-name', connection_name, 'ssid', ssid]
        if device:
            args.extend(['ifname', device])
        
        # Treat empty strings as no password
        if psk and psk.strip():
            args.extend(['wifi-sec.key-mgmt', 'wpa-psk', 'wifi-sec.psk', psk])
        else:
            args.extend(['wifi-sec.key-mgmt', 'none'])
        
        if mode == 'ap':
            args.extend(['mode', 'ap'])
        
        if ipv4_method:
            args.extend(['ipv4.method', ipv4_method])
        
        if ipv6_disabled:
            args.extend(['ipv6.method', 'ignore'])
        
        try:
            await self._run_nmcli(*args)
            # Set priority
            await self._run_nmcli('connection', 'modify', connection_name, 'connection.autoconnect-priority', str(priority))
            return True
        except RuntimeError as error:
            logger.warning('Failed to add/update connection %s: %s', connection_name, error)
            return False

    async def apply_wifi_config(self, device: str, ap_config, station_configs: list, prefix: str = 'apb-') -> bool:
        logger.info('Applying WiFi configuration with %s prefix', prefix)
        
        # Delete old APB connections
        old_connections = await self.list_connections(prefix)
        for conn in old_connections:
            logger.debug('Deleting old connection: %s', conn)
            await self.delete_connection(conn)
        
        # Create AP connection
        ap_name = f'{prefix}ap'
        logger.debug('Creating AP connection: %s', ap_name)
        if not await self.add_or_update_connection(
            ap_name,
            ap_config.ssid,
            ap_config.psk,
            mode='ap',
            priority=0,
            device=device,
            ipv4_method='shared',
            ipv6_disabled=True,
        ):
            return False
        
        # Create station connections
        for i, station in enumerate(station_configs):
            # Higher index = lower priority (100 for first, 90 for second, etc.)
            priority = 100 - (i * 10)
            station_name = f'{prefix}{station.ssid}'
            logger.debug('Creating station connection: %s (priority %s)', station_name, priority)
            if not await self.add_or_update_connection(
                station_name,
                station.ssid,
                station.psk,
                priority=priority,
                device=device,
            ):
                return False
        
        logger.info('WiFi configuration applied successfully')
        return True

    async def scan_ssids(self, device: str) -> set[str]:
        stdout = await self._run_nmcli('-g', 'SSID', 'device', 'wifi', 'list', 'ifname', device, '--rescan', 'yes')
        # Terse nmcli output backslash-escapes ':' and '\'
        return {re.sub(r'\\(.)', r'\1', line) for line in stdout.splitlines() if line}

    async def _run_nmcli_fields(self, fields: tuple[str, ...], command: str, *args) -> list[dict[str, str]]:
        stdout = await self._run_nmcli('-g', ','.join(fields), command, *args)
        return [dict(zip(fields, tuple(line.split(':')))) for line in stdout.splitlines()]

    async def _run_nmcli(self, *args) -> str:
        arguments = ['sudo', 'nmcli', *args]
        process = await asyncio.create_subprocess_exec(
            *arguments,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        if process.returncode != 0:
            # These errors are logged and served by /api/logs, so strip passwords
            secrets = [value for name, value in zip(arguments, arguments[1:]) if name in _SECRET_ARGUMENTS]
            message = stderr.decode()
            for secret in secrets:
                message = message.replace(secret, '***')
            command = ' '.join(
                '***' if index and arguments[index - 1] in _SECRET_ARGUMENTS else argument
                for index, argument in enumerate(arguments)
            )
            raise RuntimeError(f'Command {command} failed with error: {message}')
        return stdout.decode()
