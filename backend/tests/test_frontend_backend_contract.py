import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
BACKEND_MAIN = ROOT / 'backend' / 'main.py'
FRONTEND_API = ROOT / 'frontend' / 'src' / 'features' / 'app' / 'api.jsx'
FRONTEND_APP = ROOT / 'frontend' / 'src' / 'App.jsx'
ESP32_WEBSERVER = ROOT / 'esp32' / 'src' / 'webserver.cpp'


def _parse_backend_routes() -> dict[str, set[str]]:
    text = BACKEND_MAIN.read_text()
    routes: dict[str, set[str]] = {}

    for path, methods_group in re.findall(r"@app\.route\('([^']+)'(?:, methods=\[([^\]]+)\])?\)", text):
        if methods_group:
            methods = set(re.findall(r"'([A-Z]+)'", methods_group))
        else:
            methods = {'GET'}
        routes.setdefault(path, set()).update(methods)

    return routes


def _parse_frontend_calls() -> dict[str, tuple[str, str]]:
    text = FRONTEND_API.read_text()
    calls: dict[str, tuple[str, str]] = {}

    fetch_pattern = re.compile(
        r"export const (\w+) = async [^=]*=> await fetchJson\('([^']+)'(?:,\s*\{\s*method:\s*'([A-Z]+)'\s*\})?\)"
    )
    payload_pattern = re.compile(
        r"export const (\w+) = async [^=]*=> await payloadJson\('([^']+)',\s*'([A-Z]+)'"
    )

    for name, path, method in fetch_pattern.findall(text):
        calls[name] = (path, method or 'GET')
    for name, path, method in payload_pattern.findall(text):
        calls[name] = (path, method)

    return calls


def test_frontend_api_calls_match_esp32_routes():
    esp32_text = ESP32_WEBSERVER.read_text()
    frontend_calls = _parse_frontend_calls()

    implemented_contract = {
        'fetchConfig': ('/api/config', 'GET'),
        'saveConfig': ('/api/config/write', 'POST'),
        'saveWiFiAccessPointConfig': ('/api/config/accessPoint', 'POST'),
        'saveWiFiStationConfig': ('/api/config/station', 'POST'),
        'removeWiFiStationConfig': ('/api/config/station', 'DELETE'),
        'setStatusLedDuty': ('/api/config/statusLedDuty', 'POST'),
        'setFanDuty': ('/api/config/fanDuty', 'POST'),
        'setPowerSourceType': ('/api/config/powerSourceType', 'POST'),
        'fetchHistory': ('/api/history', 'GET'),
        'fetchPWMOutputs': ('/api/pwmOutputs', 'GET'),
        'fetchStatus': ('/api/status', 'GET'),
        'fetchAppInfo': ('/api/info', 'GET'),
        'fetchRestart': ('/api/restart', 'POST'),
        'fetchReconnectWiFi': ('/api/wifi/connect', 'POST'),
        'setPWMOutput': ('/api/pwmOutput', 'POST'),
        'fetchButtons': ('/api/buttons', 'GET'),
        'setButtonActions': ('/api/config/button', 'POST'),
    }

    for call_name, expected in implemented_contract.items():
        assert call_name in frontend_calls, f'Missing frontend API call: {call_name}'
        assert frontend_calls[call_name] == expected, f'Frontend API call mismatch for {call_name}'

        route_path, route_method = expected
        route_lines = [line for line in esp32_text.splitlines() if f'"{route_path}"' in line]
        assert any(f'HTTP_{route_method}' in line for line in route_lines), (
            f'Missing ESP32 route: {route_method} {route_path}'
        )


def test_frontend_has_no_pinout_configuration_calls():
    assert not any(path in ('/api/config/pinout', '/api/config/pinouts')
                   for path, _method in _parse_frontend_calls().values())


def test_frontend_sse_contract_matches_esp32_event_name():
    esp32_text = ESP32_WEBSERVER.read_text()
    frontend_text = FRONTEND_APP.read_text()

    assert "EventSource('/api/events')" in frontend_text
    assert "addEventListener('status'" in frontend_text
    assert 'this->events.send(eventsString.data(), "status"' in esp32_text


def test_frontend_wifi_calls_match_cpython_routes():
    backend_routes = _parse_backend_routes()
    frontend_calls = _parse_frontend_calls()

    for call_name in ('saveWiFiAccessPointConfig', 'saveWiFiStationConfig', 'removeWiFiStationConfig',
                      'fetchButtons', 'setButtonActions'):
        path, method = frontend_calls[call_name]
        assert method in backend_routes.get(path, set()), f'Missing CPython route: {method} {path}'


def test_frontend_calls_match_cpython_routes():
    backend_routes = _parse_backend_routes()
    frontend_calls = _parse_frontend_calls()

    for path, method in frontend_calls.values():
        assert method in backend_routes.get(path, set()), f'Missing CPython route: {method} {path}'


def test_frontend_status_event_matches_cpython():
    backend_text = BACKEND_MAIN.read_text()
    assert "event='status'" in backend_text
    assert "'pwmOutputs'" in backend_text
    assert "'app'" in backend_text
