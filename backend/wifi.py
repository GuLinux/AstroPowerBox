from utils import check_required_keys


class WiFi:
    def __init__(self, ssid: 'str', psk: 'str | None' = None):
        self._ssid = ssid
        self._psk = psk

    @property
    def ssid(self) -> 'str':
        return self._ssid

    @ssid.setter
    def ssid(self, ssid: 'str') -> 'None':
        self._ssid = ssid

    @property
    def psk(self) -> 'str | None':
        return self._psk

    @psk.setter
    def psk(self, psk: 'str | None') -> 'None':
        self._psk = psk

    @property
    def json(self) -> 'dict':
        return {
            'ssid': self.ssid,
            'psk': self.psk,
        }

    @property
    def api_json(self) -> 'dict':
        return {
            'essid': self.ssid,
            'psk': self.psk or '',
        }

    @classmethod
    def from_json(cls, json: 'dict') -> 'WiFi':
        check_required_keys(['ssid'], json)
        return WiFi(json['ssid'], json.get('psk', None))

    @classmethod
    def from_api_json(cls, json: 'dict') -> 'WiFi':
        if not isinstance(json, dict):
            raise ValueError('Wi-Fi configuration must be an object')
        check_required_keys(['essid', 'psk'], json)
        if not isinstance(json['essid'], str) or not isinstance(json['psk'], str):
            raise ValueError('Wi-Fi essid and psk must be strings')
        return WiFi(json['essid'], json['psk'])

    @classmethod
    def from_json_list(cls, json: 'list') -> 'list[WiFi]':
        return [WiFi.from_json(wifi) for wifi in json]

    @classmethod
    def to_json_list(cls, json: 'list') -> 'list[dict]':
        return [wifi.json for wifi in json]

    def __str__(self):
        return f'WiFi{self.json}'

    def __repr__(self):
        return self.__str__()

