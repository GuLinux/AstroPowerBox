import logging
import math
import time

from .i2c_errors import ReadFailureLog

logger = logging.getLogger(__name__)


class AmbientSensor:
    def __init__(self, config):
        if not isinstance(config, dict) or config.get('type') not in ('sht31', 'sht4x'):
            raise ValueError('ambient_sensor must specify type sht31 or sht4x')
        self.type = config['type']
        bus = config.get('i2c_bus')
        if isinstance(bus, bool) or not isinstance(bus, int) or bus < 0:
            raise ValueError('ambient_sensor i2c_bus must be a non-negative integer')
        address = config.get('i2c_addr')
        try:
            if isinstance(address, bool) or not isinstance(address, (int, str)):
                raise ValueError
            address = int(address, 0) if isinstance(address, str) else address
            if not 0x03 <= address <= 0x77 or (self.type == 'sht31' and address not in (0x44, 0x45)):
                raise ValueError
        except ValueError:
            raise ValueError('ambient_sensor i2c_addr must be a valid 7-bit I2C address') from None
        self.bus_number = bus
        self.address = address
        self._bus = None
        self._sensor = None
        self._next_read = 0.0
        self._reading = None
        self._failures = ReadFailureLog(logger, self.type.upper(), bus, address)

    def read(self):
        now = time.monotonic()
        if now < self._next_read:
            return self._reading
        try:
            if self._sensor is None:
                from adafruit_extended_bus import ExtendedI2C

                self._bus = ExtendedI2C(self.bus_number)
                if self.type == 'sht31':
                    from adafruit_sht31d import SHT31D

                    self._sensor = SHT31D(self._bus, address=self.address)
                else:
                    from adafruit_sht4x import SHT4x

                    self._sensor = SHT4x(self._bus, address=self.address)
            if self.type == 'sht31':
                temperature, humidity = self._sensor.temperature, self._sensor.relative_humidity
            else:
                temperature, humidity = self._sensor.measurements
            if (not math.isfinite(temperature) or not -45 <= temperature <= 125 or
                    not math.isfinite(humidity) or not 0 <= humidity <= 100):
                raise ValueError('Invalid ambient measurement')
            dewpoint = None
            if humidity > 0:
                factor = math.log(humidity / 100.0) + 17.62 * temperature / (243.12 + temperature)
                dewpoint = 243.12 * factor / (17.62 - factor)
            self._reading = {'temperature': temperature, 'humidity': humidity, 'dewpoint': dewpoint}
            self._next_read = now + 5.0
            self._failures.succeeded()
        except Exception as error:
            self._failures.failed(error)
            if self._bus is not None:
                try:
                    self._bus.deinit()
                except Exception:
                    logger.exception('Failed to close ambient sensor I2C bus')
            self._bus = None
            self._sensor = None
            self._reading = None
            self._next_read = now + 5.0
        return self._reading
