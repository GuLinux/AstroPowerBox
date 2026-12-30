from protocols.config_storage import ConfigStorage
import protocols.config
from button_actions import button_assignments
from wifi import WiFi

class Config(protocols.config.Config):
    _status_led_duty: float
    _fan_duty: float
    _ap: WiFi
    _stations: list[WiFi]
    _wlan_interface: str
    _pwm_output_startup: dict[str, dict]
    _pd_voltage: int
    _power_source_type: str

    def __init__(self, storage: ConfigStorage):
        self.storage = storage
        self.load()

    @property
    def ap(self) -> WiFi:
        return self._ap

    @ap.setter
    def ap(self, ap: WiFi) -> None:
        self._ap = ap

    @property
    def stations(self) -> list[WiFi]:
        return self._stations

    @stations.setter
    def stations(self, stations: list[WiFi]) -> None:
        self._stations = stations

    @property
    def status_led_duty(self) -> float:
        return self._status_led_duty
    
    @status_led_duty.setter
    def status_led_duty(self, duty: float) -> None:
        self._status_led_duty = duty

    @property
    def fan_duty(self) -> float:
        return self._fan_duty

    @fan_duty.setter
    def fan_duty(self, duty: float) -> None:
        self._fan_duty = duty

    @property
    def wlan_interface(self) -> str:
        return self._wlan_interface

    @wlan_interface.setter
    def wlan_interface(self, wlan_interface: str) -> None:
        self._wlan_interface = wlan_interface

    @property
    def pwm_output_startup(self) -> dict[str, dict]:
        return self._pwm_output_startup

    @pwm_output_startup.setter
    def pwm_output_startup(self, pwm_output_startup: dict[str, dict]) -> None:
        self._pwm_output_startup = pwm_output_startup

    @property
    def pd_voltage(self) -> int:
        return self._pd_voltage

    @pd_voltage.setter
    def pd_voltage(self, pd_voltage: int) -> None:
        self._pd_voltage = pd_voltage

    @property
    def power_source_type(self) -> str:
        return self._power_source_type

    @power_source_type.setter
    def power_source_type(self, power_source_type: str) -> None:
        self._power_source_type = power_source_type

    @property
    def button_actions(self) -> list[dict[str, str]]:
        return self._button_actions

    @property
    def wifi_json(self) -> dict:
        stations = self._stations[:5]
        stations.extend(WiFi('', '') for _ in range(5 - len(stations)))
        return {
            'status': 'ok',
            'accessPoint': self._ap.api_json,
            'stations': [station.api_json for station in stations],
            'retries': 3,
            'reconnectOnDisconnect': True,
        }

    @property
    def json(self) -> dict:
        return {
            **self.wifi_json,
            'ledDuty': self._status_led_duty,
            'fanDuty': self._fan_duty,
            'pdVoltage': self._pd_voltage,
            'powerSourceType': self._power_source_type,
        }

    def load(self) -> None:
        self._ap, stations = self.storage.load_wifi()
        self._stations = stations[:5]
        status_led_duty = self.storage.load_float('stLedDuty', default=1.0)
        fan_duty = self.storage.load_float('fanDuty', default=1.0)
        self._status_led_duty = 1.0 if status_led_duty is None else float(status_led_duty)
        self._fan_duty = 1.0 if fan_duty is None else float(fan_duty)
        self._pd_voltage = self.storage.load_int('pdVoltage', default=0) or 0
        self._power_source_type = self.storage.load_str('powerSourceType', default='AC') or 'AC'
        self._wlan_interface = self.storage.load_str('wlanInterface', default='') or ''
        self._button_actions = button_assignments(self.storage.load_json('buttonActions', default=[]))
        startup_raw = self.storage.load_json('pwmOutputStartup', default={}) or {}
        self._pwm_output_startup = {}
        if isinstance(startup_raw, dict):
            for pin_id, profile in startup_raw.items():
                if isinstance(profile, dict):
                    self._pwm_output_startup[str(pin_id)] = dict(profile)
                else:
                    # Backward compatibility: old format stored duty directly.
                    try:
                        duty = float(profile)
                    except (TypeError, ValueError):
                        continue
                    self._pwm_output_startup[str(pin_id)] = {
                        'mode': 'fixed',
                        'max_duty': duty,
                        'min_duty': 0.0,
                        'target_temperature': None,
                        'dewpoint_offset': None,
                        'ramp_offset': 0.0,
                    }

    def save(self) -> None:
        self.storage.save_wifi(self._stations, self._ap)
        self.storage.save_float('stLedDuty', self._status_led_duty)
        self.storage.save_float('fanDuty', self._fan_duty)
        self.storage.save_int('pdVoltage', self._pd_voltage)
        self.storage.save_str('powerSourceType', self._power_source_type)
        self.storage.save_str('wlanInterface', self._wlan_interface)
        self.storage.save_json('pwmOutputStartup', self._pwm_output_startup)
        self.storage.save_json('buttonActions', self._button_actions)

    def __str__(self):
        return f'Config{self.json}'

    def __repr__(self):
        return self.__str__()