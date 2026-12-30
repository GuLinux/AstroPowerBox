import logging
import math
import threading
import time

from .i2c_errors import ReadFailureLog

logger = logging.getLogger(__name__)

# (charge %, per-cell voltage) pairs, same table as the ESP32 firmware
_LIPO_CHARGE_MAP = (
    (95, 4.15), (90, 4.11), (85, 4.08), (80, 4.02), (75, 3.98), (70, 3.95), (65, 3.91),
    (60, 3.87), (55, 3.85), (50, 3.84), (45, 3.82), (40, 3.80), (35, 3.79), (30, 3.77),
    (25, 3.75), (20, 3.73), (15, 3.71), (10, 3.69), (5, 3.61), (0, 3.27),
)


def estimate_charge(power_source_type: str, bus_voltage: float) -> float:
    if power_source_type != 'lipo_3c':
        return 100.0
    cell_voltage = bus_voltage / 3
    return float(next((charge for charge, voltage in _LIPO_CHARGE_MAP if cell_voltage > voltage), 0))


class PowerMonitor:
    def __init__(self, config):
        if not isinstance(config, dict) or config.get('type') != 'ina219':
            raise ValueError('power_monitor must specify type ina219')
        bus = config.get('i2c_bus')
        if isinstance(bus, bool) or not isinstance(bus, int) or bus < 0:
            raise ValueError('power_monitor i2c_bus must be a non-negative integer')
        address = config.get('i2c_addr')
        try:
            if isinstance(address, bool) or not isinstance(address, (int, str)):
                raise ValueError
            address = int(address, 0) if isinstance(address, str) else address
            if not 0x03 <= address <= 0x77:
                raise ValueError
        except ValueError:
            raise ValueError('power_monitor i2c_addr must be a valid 7-bit I2C address') from None
        try:
            if isinstance(config.get('shunt_ohms'), bool):
                raise ValueError
            shunt = float(config['shunt_ohms'])
            if not math.isfinite(shunt) or shunt <= 0:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise ValueError('power_monitor shunt_ohms must be a positive finite number') from None
        self.bus_number = bus
        self.address = address
        self.shunt_ohms = shunt
        self._bus = None
        self._sensor = None
        self._reading = None
        self._next_read = 0.0
        self._lock = threading.Lock()
        self._failures = ReadFailureLog(logger, 'INA219', bus, address)

    def read(self):
        with self._lock:
            now = time.monotonic()
            if now < self._next_read:
                return self._reading
            try:
                if self._sensor is None:
                    from adafruit_extended_bus import ExtendedI2C
                    from adafruit_ina219 import INA219

                    self._bus = ExtendedI2C(self.bus_number)
                    self._sensor = INA219(self._bus, addr=self.address)
                voltage = self._sensor.bus_voltage
                shunt_voltage = self._sensor.shunt_voltage
                # The driver configures gain 8; saturation makes current unknowable.
                current = shunt_voltage / self.shunt_ohms if abs(shunt_voltage) < 0.32 else None
                self._reading = {
                    'busVoltage': voltage,
                    'current': current,
                    'power': voltage * current if current is not None else None,
                    'shuntVoltage': shunt_voltage,
                    'charge': None,
                }
                self._next_read = now + 1.0
                self._failures.succeeded()
            except Exception as error:
                self._failures.failed(error)
                if self._bus is not None:
                    try:
                        self._bus.deinit()
                    except Exception:
                        logger.exception('Failed to close INA219 I2C bus')
                self._bus = None
                self._sensor = None
                self._reading = None
                self._next_read = now + 5.0
            return self._reading
