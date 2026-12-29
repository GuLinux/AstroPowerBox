from protocols.config_storage import ConfigStorage
from protocols.typing_compat import Protocol
from wifi import WiFi

class Config(Protocol):
    def __init__(self, storage: ConfigStorage):
        pass

    @property
    def ap(self) -> WiFi:
        raise NotImplementedError()

    @ap.setter
    def ap(self, ap: WiFi) -> None:
        raise NotImplementedError()

    @property
    def stations(self) -> list[WiFi]:
        raise NotImplementedError()

    @stations.setter
    def stations(self, stations: list[WiFi]) -> None:
        raise NotImplementedError() 

    @property
    def wifi_json(self) -> dict:
        raise NotImplementedError()

    @property
    def status_led_duty(self) -> float:
        raise NotImplementedError()
    
    @status_led_duty.setter
    def status_led_duty(self, duty: float) -> None:
        raise NotImplementedError()

    @property
    def fan_duty(self) -> float:
        raise NotImplementedError()

    @fan_duty.setter
    def fan_duty(self, duty: float) -> None:
        raise NotImplementedError()

    @property
    def pd_voltage(self) -> int:
        raise NotImplementedError()

    @pd_voltage.setter
    def pd_voltage(self, pd_voltage: int) -> None:
        raise NotImplementedError()

    @property
    def power_source_type(self) -> str:
        raise NotImplementedError()

    @power_source_type.setter
    def power_source_type(self, power_source_type: str) -> None:
        raise NotImplementedError()

    @property
    def wlan_interface(self) -> str:
        raise NotImplementedError()

    @wlan_interface.setter
    def wlan_interface(self, wlan_interface: str) -> None:
        raise NotImplementedError()

    @property
    def pwm_output_startup(self) -> dict[str, dict]:
        raise NotImplementedError()

    @pwm_output_startup.setter
    def pwm_output_startup(self, pwm_output_startup: dict[str, dict]) -> None:
        raise NotImplementedError()

    @property
    def button_actions(self) -> list[dict[str, str]]:
        ...

    def load(self) -> None:
        raise NotImplementedError()

    def save(self) -> None:
        raise NotImplementedError()
