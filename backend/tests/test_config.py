from config import Config


class MemoryStorage:
    def __init__(self, initial=None):
        self.data = initial or {}

    def load_str(self, key, maximum_size=1024, default=''):
        return self.data.get(key, default)

    def load_int(self, key, default=0):
        return self.data.get(key, default)

    def load_float(self, key, default=0.0):
        return self.data.get(key, default)

    def load_json(self, key, maximum_size=1024, default=None):
        if default is None:
            default = {}
        return self.data.get(key, default)

    def save_str(self, key, value):
        self.data[key] = value

    def save_int(self, key, value):
        self.data[key] = value

    def save_float(self, key, value):
        self.data[key] = value

    def save_json(self, key, value):
        self.data[key] = value

    def save_wifi(self, stations, ap):
        from wifi import WiFi
        self.save_json('stations', WiFi.to_json_list(stations))
        self.save_json('ap', ap.json)

    def load_wifi(self):
        from wifi import WiFi

        stations_json = self.load_json('stations', default=[])
        if type(stations_json) is not list:
            raise ValueError('Stations config must be a JSON array')

        ap_json = self.load_json('ap', default=WiFi(ssid='AstroPowerBox', psk='astropowerbox').json)
        if type(ap_json) is not dict:
            raise ValueError('AP config must be a JSON object')

        return WiFi.from_json(ap_json), WiFi.from_json_list(stations_json)


def test_config_loads_defaults_when_storage_is_empty():
    cfg = Config(MemoryStorage())

    assert cfg.ap.ssid == 'AstroPowerBox'
    assert cfg.ap.psk == 'astropowerbox'
    assert cfg.stations == []
    assert cfg.status_led_duty == 1.0
    assert cfg.fan_duty == 1.0
    assert cfg.wlan_interface == ''
    assert cfg.pwm_output_startup == {}


def test_config_preserves_zero_duty_values():
    cfg = Config(MemoryStorage({'stLedDuty': 0.0, 'fanDuty': 0.0}))

    assert cfg.status_led_duty == 0.0
    assert cfg.fan_duty == 0.0


def test_config_limits_wifi_stations_to_firmware_slot_count():
    stations = [{'ssid': f'Home{index}', 'psk': ''} for index in range(7)]
    cfg = Config(MemoryStorage({'stations': stations}))

    assert len(cfg.wifi_json['stations']) == 5
    assert cfg.wifi_json['stations'][-1]['essid'] == 'Home4'

def test_config_save_persists_settings():
    storage = MemoryStorage()
    cfg = Config(storage)

    cfg.status_led_duty = 0.42
    cfg.fan_duty = 0.35
    cfg.pd_voltage = 12
    cfg.power_source_type = 'lipo_3c'
    cfg.wlan_interface = 'wlan1'
    cfg.pwm_output_startup = {
        'heater_0': {
            'mode': 'target_temperature',
            'max_duty': 0.6,
            'min_duty': 0.2,
            'target_temperature': 20.0,
            'dewpoint_offset': None,
            'ramp_offset': 1.5,
            'duty': 0.6,
        }
    }
    cfg.save()

    assert storage.data['stLedDuty'] == 0.42
    assert storage.data['fanDuty'] == 0.35
    assert storage.data['pdVoltage'] == 12
    assert storage.data['powerSourceType'] == 'lipo_3c'
    assert 'pinoutFile' not in storage.data
    assert storage.data['wlanInterface'] == 'wlan1'
    assert storage.data['pwmOutputStartup']['heater_0']['mode'] == 'target_temperature'
    assert storage.data['pwmOutputStartup']['heater_0']['max_duty'] == 0.6


def test_config_json_excludes_legacy_pinout_file():
    cfg = Config(MemoryStorage({'pinoutFile': 'pinout_esp32_wroom_v1.json'}))
    cfg.fan_duty = 0.5
    cfg.pwm_output_startup = {
        'output_0': {
            'mode': 'fixed',
            'max_duty': 0.4,
            'min_duty': 0.0,
            'target_temperature': None,
            'dewpoint_offset': None,
            'ramp_offset': 0.0,
            'duty': 0.4,
        }
    }

    payload = cfg.json
    assert 'pinoutFile' not in payload
    assert payload['status'] == 'ok'
    assert payload['accessPoint'] == {'essid': 'AstroPowerBox', 'psk': 'astropowerbox'}
    assert len(payload['stations']) == 5
    assert payload['ledDuty'] == 1.0
    assert 'pwmOutputStartup' not in payload
    assert payload['fanDuty'] == 0.5
    assert cfg.pwm_output_startup['output_0']['max_duty'] == 0.4


def test_config_load_upgrades_legacy_pwm_startup_duty_values():
    cfg = Config(MemoryStorage({'pwmOutputStartup': {'output_0': 0.5}}))

    assert cfg.pwm_output_startup['output_0']['mode'] == 'fixed'
    assert cfg.pwm_output_startup['output_0']['max_duty'] == 0.5
