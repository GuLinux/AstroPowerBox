import errno

# NACK errnos, depending on the I2C adapter driver
_NACK_ERRNOS = (errno.ENXIO, errno.EREMOTEIO)


class ReadFailureLog:
    """Logs a sensor failure when it first happens, not on every retry."""

    def __init__(self, logger, device, bus_number, address):
        self._logger = logger
        self._device = device
        self._bus_number = bus_number
        self._address = address
        self._last_error = None

    def failed(self, error):
        # adafruit_bus_device reports a failed probe as this ValueError
        not_found = (str(error).startswith('No I2C device at address') or
                     (isinstance(error, OSError) and error.errno in _NACK_ERRNOS))
        key = 'not found' if not_found else repr(error)
        if key == self._last_error:
            return
        self._last_error = key
        if not_found:
            self._logger.warning('Device %s not found at address %#x on I2C bus %s',
                                 self._device, self._address, self._bus_number)
        else:
            self._logger.error('%s read failed at address %#x on I2C bus %s: %r',
                               self._device, self._address, self._bus_number, error)

    def succeeded(self):
        if self._last_error is not None:
            self._logger.info('Device %s at address %#x on I2C bus %s is responding again',
                              self._device, self._address, self._bus_number)
            self._last_error = None
