from microdot import Microdot, send_file
from microdot.sse import with_sse
import logging
import math
import os
import platform
import socket
import sys
import time
from collections import deque
from functools import partial
from board_compat import asyncio, server_port, server_debug
from board import Board
from boards.cpython.power_monitor import estimate_charge
from build_info import git_metadata
from button_actions import ACTIONS as BUTTON_ACTIONS, TRIGGERS, ButtonActions
from config import WiFi
from log_buffer import backlog_handler
from metrics import CONTENT_TYPE as METRICS_CONTENT_TYPE, format_metrics
from system_info import cpu_max_frequency_mhz

logger = logging.getLogger(__name__)

logging.basicConfig(level=logging.DEBUG if server_debug else logging.INFO)
logging.getLogger().addHandler(backlog_handler)

app = Microdot()
board = Board()
_started_at = time.monotonic()
_WIFI_STATION_SLOTS = 5
_HISTORY_MAX_ENTRIES = 300
_HISTORY_INTERVAL_S = 10
_WIFI_RECOVERY_INTERVAL_S = 30
_history_entries = deque(maxlen=_HISTORY_MAX_ENTRIES)


def _api_error(status: str, message: str, http_status: int):
    return {'status': status, 'error': message}, http_status


def _config_payload() -> dict:
    payload = dict(board.config.json)
    if not board.has_fan_output():
        payload.pop('fanDuty', None)
    return payload


def _wifi_config_payload() -> dict:
    return board.config.wifi_json


def _status_event_payload() -> dict:
    power = _power_reading()
    return {
        'ambient': _ambient_reading(),
        'power': power if power is not None else {
            'busVoltage': None,
            'current': None,
            'power': None,
            'shuntVoltage': None,
            'charge': None,
        },
        'pwmOutputs': _pwm_outputs_payload()['pwmOutputs'],
        'app': {'uptime': time.monotonic() - _started_at},
    }


def _power_reading():
    monitor = getattr(board, 'power_monitor', None)
    reading = monitor.read() if monitor is not None else None
    if reading is None:
        return None
    source = getattr(board.config, 'power_source_type', 'AC')
    return {**reading, 'charge': estimate_charge(source, reading['busVoltage'])}


def _ambient_reading():
    if hasattr(board, 'get_ambient_reading'):
        return board.get_ambient_reading()
    return getattr(board, 'ambient_reading', None)


class SSEBroadcaster:
    def __init__(self):
        self._queues = []

    def subscribe(self):
        queue = asyncio.Queue(32)
        self._queues.append(queue)
        return queue

    def unsubscribe(self, queue):
        self._queues = [item for item in self._queues if item is not queue]

    def publish(self, event_name: str, payload: dict):
        message = {'event': event_name, 'data': payload}
        for queue in self._queues:
            try:
                if queue.full():
                    try:
                        queue.get_nowait()
                    except Exception:
                        pass
            except Exception:
                pass

            try:
                queue.put_nowait(message)
            except Exception:
                asyncio.create_task(queue.put(message))


sse_broadcaster = SSEBroadcaster()
board.on_pin_update(lambda _update: sse_broadcaster.publish('status', _status_event_payload()))


def _clamp_duty(value) -> float:
    try:
        duty = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, duty))


def _optional_float(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clamp_range(value, minimum: float, maximum: float, default: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _payload_float(payload: dict, key: str, minimum: float, maximum: float, required: bool = False) -> float | None:
    if key not in payload:
        if required:
            raise ValueError(f'{key} is required')
        return None
    value = payload[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{key} must be a number')
    parsed = float(value)
    if not math.isfinite(parsed) or not minimum <= parsed <= maximum:
        raise ValueError(f'{key} must be between {minimum:g} and {maximum:g}')
    return parsed


def _build_startup_profile(payload: dict, duty: float, current_state: dict) -> dict:
    mode = str(payload.get('mode') or ('fixed' if bool(current_state.get('on', False)) else 'off'))
    if mode == 'off':
        duty = 0.0

    max_duty = _clamp_duty(payload.get('max_duty', duty))
    min_duty = _clamp_duty(payload.get('min_duty', 0.0))

    return {
        'mode': mode,
        'duty': duty,
        'max_duty': max_duty,
        'min_duty': min_duty,
        'target_temperature': _optional_float(payload.get('target_temperature')) if mode == 'target_temperature' else None,
        'dewpoint_offset': _optional_float(payload.get('dewpoint_offset')) if mode == 'dewpoint' else None,
        'ramp_offset': _clamp_range(payload.get('ramp_offset', 0.0), 0.0, 20.0, 0.0),
    }


def _pwm_control_pin_ids() -> list[str]:
    pin_ids = []
    for pin in board.pin_status_snapshot().get('pins', []):
        if pin.get('kind') != 'pwm':
            continue
        if pin.get('role') not in ('heater', 'output'):
            continue
        pin_id = pin.get('id')
        if pin_id in board.output_pins:
            pin_ids.append(pin_id)
    return pin_ids


def _pwm_outputs_payload() -> dict:
    snapshot_by_id = {pin.get('id'): pin for pin in board.pin_status_snapshot().get('pins', [])}
    pwm_outputs = []
    for pin_id in _pwm_control_pin_ids():
        state = snapshot_by_id.get(pin_id, {})
        startup_profiles = getattr(board.config, 'pwm_output_startup', {})
        startup_profile = startup_profiles.get(pin_id) if isinstance(startup_profiles, dict) else None
        apply_at_startup = isinstance(startup_profile, dict)
        active_profile = getattr(board, '_active_pwm_profiles', {}).get(pin_id)

        mode = 'fixed' if state.get('on', False) else 'off'
        max_duty = _clamp_duty(state.get('duty', 0.0))
        min_duty = 0.0
        target_temperature = None
        dewpoint_offset = None
        ramp_offset = 0.0

        unavailable_startup = isinstance(startup_profile, dict) and startup_profile.get('mode', 'fixed') not in ('off', 'fixed') and active_profile is None
        current_profile = active_profile
        if isinstance(current_profile, dict):
            mode = str(current_profile.get('mode', mode))
            max_duty = _clamp_duty(current_profile.get('max_duty', max_duty))
            min_duty = _clamp_duty(current_profile.get('min_duty', min_duty))
            target_temperature = _optional_float(current_profile.get('target_temperature'))
            dewpoint_offset = _optional_float(current_profile.get('dewpoint_offset'))
            ramp_offset = _optional_float(current_profile.get('ramp_offset'))
            ramp_offset = 0.0 if ramp_offset is None else max(0.0, ramp_offset)

        supported_modes = ['off', 'fixed']
        if (hasattr(board, 'automatic_pwm_available') and board.automatic_pwm_available()
                and board.has_temperature_sensor(pin_id)):
            supported_modes.append('target_temperature')
            ambient = _ambient_reading()
            if ambient and ambient.get('dewpoint') is not None:
                supported_modes.append('dewpoint')
        pwm_output = {
            'type': 'heater' if state.get('role') == 'heater' else 'output',
            'active': bool(state.get('on', False)),
            'duty': _clamp_duty(state.get('duty', 0.0)),
            'mode': mode,
            'max_duty': max_duty,
            'apply_at_startup': apply_at_startup,
            'has_temperature': state.get('temperature') is not None,
            'supported_modes': supported_modes,
        }
        if unavailable_startup:
            pwm_output['startup_profile_unsupported'] = True
        temperature = state.get('temperature')
        if temperature is not None:
            pwm_output['temperature'] = temperature
        if mode in ('target_temperature', 'dewpoint'):
            pwm_output['min_duty'] = min_duty
            pwm_output['ramp_offset'] = ramp_offset
        if mode == 'target_temperature' and target_temperature is not None:
            pwm_output['target_temperature'] = target_temperature
        if mode == 'dewpoint' and dewpoint_offset is not None:
            pwm_output['dewpoint_offset'] = dewpoint_offset
        pwm_outputs.append(pwm_output)
    return {'pwmOutputs': pwm_outputs}

def try_send_file(path):
    try:
        return send_file(path, compressed=True, file_extension='.gz')
    except FileNotFoundError:
        return send_file(path)


@app.route('/')
async def index(request):
        return try_send_file('static/index.html')

@app.route('/assets/<path:path>')
async def asset(request, path):
    return try_send_file('static/assets/' + path)

@app.route('/api/config/write', methods=['POST'])
async def write_config(request):
    board.config.save()
    return _config_payload()

@app.route('/api/config/station', methods=['POST', 'DELETE'])
async def set_wifi_stations(request):
    payload = request.json
    if not isinstance(payload, dict):
        return _api_error('bad_request', 'request body must be an object', 400)
    index = payload.get('index')
    if isinstance(index, bool) or not isinstance(index, int):
        return _api_error('bad_request', 'index must be an integer', 400)
    if not 0 <= index < _WIFI_STATION_SLOTS:
        return _api_error('bad_request', 'index is outside the configured station slots', 400)

    stations = board.config.stations
    stations.extend(WiFi('', '') for _ in range(_WIFI_STATION_SLOTS - len(stations)))
    if request.method == 'POST':
        try:
            station = WiFi.from_api_json(payload)
        except (KeyError, TypeError, ValueError) as error:
            return _api_error('bad_request', str(error), 400)
        if not station.ssid:
            return _api_error('bad_request', 'essid must not be empty', 400)
        stations[index] = station
    else:
        stations[index] = WiFi('', '')
    board.config.stations = stations
    return _wifi_config_payload()

@app.route('/api/config/accessPoint', methods=['POST', 'DELETE'])
async def set_wifi_access_point(request):
    if request.method == 'DELETE':
        board.config.ap = WiFi('', '')
    else:
        payload = request.json
        if not isinstance(payload, dict):
            return _api_error('bad_request', 'request body must be an object', 400)
        try:
            board.config.ap = WiFi.from_api_json(payload)
        except (KeyError, TypeError, ValueError) as error:
            return _api_error('bad_request', str(error), 400)
        if not board.config.ap.ssid:
            return _api_error('bad_request', 'essid must not be empty', 400)
    return _wifi_config_payload()

@app.route('/api/config/statusLedDuty', methods=['POST'])
async def set_status_led_duty(request):
    payload = request.json
    if not isinstance(payload, dict):
        return _api_error('bad_request', 'request body must be an object', 400)
    try:
        duty = _payload_float(payload, 'duty', 0.0, 1.0, required=True)
    except ValueError as error:
        return _api_error('bad_request', str(error), 400)
    if duty is None:
        return _api_error('bad_request', 'duty is required', 400)
    board.config.status_led_duty = duty
    return {'status': 'ok', 'duty': duty}

@app.route('/api/config')
async def get_config(request):
    return _config_payload()


def _buttons_payload() -> dict:
    return {
        'buttons': [{'index': index, **board.config.button_actions[index]} for index in range(len(board.button_pins))],
        'actions': [{'id': action, 'label': label} for action, label in BUTTON_ACTIONS.items()],
    }


@app.route('/api/buttons')
async def get_buttons(request):
    return _buttons_payload()


@app.route('/api/config/button', methods=['POST'])
async def set_button_actions(request):
    payload = request.json
    if not isinstance(payload, dict):
        return _api_error('bad_request', 'request body must be an object', 400)
    index = payload.get('index')
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(board.button_pins):
        return _api_error('bad_request', 'invalid button index', 400)
    changes = {trigger: payload[trigger] for trigger in TRIGGERS if payload.get(trigger) is not None}
    if not all(isinstance(action, str) and action in BUTTON_ACTIONS for action in changes.values()):
        return _api_error('bad_request', 'invalid button action', 400)
    board.config.button_actions[index].update(changes)
    return _buttons_payload()


@app.route('/api/status')
async def get_status(request):
    return {
        'status': 'ok',
        'uptime': time.monotonic() - _started_at,
        'has_power_monitor': _power_reading() is not None,
        'has_ambient_sensor': _ambient_reading() is not None,
        'has_serial': False,
        'has_ota': False,
        'pdVoltageRequested': board.config.pd_voltage,
    }


@app.route('/api/history')
async def get_history(request):
    return {
        'now': int(time.monotonic() - _started_at),
        'entries': list(_history_entries),
    }


def _record_history_entry(status: dict | None = None):
    status = status if status is not None else _status_event_payload()
    ambient = status['ambient']
    power = status['power']
    pwm_outputs = [
        {
            'duty': output['duty'] if output['active'] else 0.0,
            'temperature': output.get('temperature'),
        }
        for output in status['pwmOutputs']
    ]
    _history_entries.append({
        'uptime': int(status['app']['uptime']),
        'ambientTemperature': ambient.get('temperature') if ambient else None,
        'ambientHumidity': ambient.get('humidity') if ambient else None,
        'ambientDewpoint': ambient.get('dewpoint') if ambient else None,
        'pwmOutputs': pwm_outputs,
        'busVoltage': power['busVoltage'],
        'power': power['power'],
        'current': power['current'],
    })


@app.route('/api/info')
async def get_info(request):
    stat = os.statvfs('/')
    total_space = stat.f_blocks * stat.f_frsize
    free_space = stat.f_bfree * stat.f_frsize
    build = await asyncio.to_thread(git_metadata)
    hardware = getattr(board, 'pinout_config', {}).get('hardware')
    build['environment'] = hardware if isinstance(hardware, str) and hardware else None

    return {
        'status': 'ok',
        'mem': {
            'heapSize': None,
            'freeHeap': None,
            'usedHeap': None,
            'maxAllocHeap': None,
            'freePsRam': None,
            'psRamSize': None,
            'usedPsRam': None,
            'maxAllocPsRam': None,
        },
        'sketch': {
            'totalSpace': total_space,
            'size': total_space - free_space,
            'MD5': None,
            'sdkVersion': platform.platform(),
        },
        'esp': {
            'chipModel': os.uname().machine,
            'chipCores': os.cpu_count() or 1,
            'cpuFreqMHz': None,
            'cpuFreqMaxMHz': cpu_max_frequency_mhz(),
        },
        'build': build,
    }


@app.route('/api/restart', methods=['POST'])
async def restart(request):
    asyncio.create_task(_restart_process())
    return {'status': 'restarting'}


async def _restart_process():
    await asyncio.sleep(0.25)
    try:
        os.execv(sys.executable, [sys.executable, *sys.argv])
    except OSError:
        logger.exception('Failed to restart CPython backend')


@app.route('/api/wifi/connect', methods=['POST'])
async def reconnect_wifi(request):
    await board.wifi_manager.connect_stations()
    return _wifi_config_payload()


@app.route('/api/wifi')
async def get_wifi_status(request):
    return {
        'status': 'ok',
        'wifi': await board.wifi_manager.get_api_status(),
    }


@app.route('/api/pwmOutputs')
async def get_pwm_outputs(request):
    return {'status': 'ok', **_pwm_outputs_payload()}


@app.route('/api/pwmOutput', methods=['POST'])
async def set_pwm_output(request):
    payload = request.json
    if not isinstance(payload, dict):
        return _api_error('bad_request', 'request body must be an object', 400)

    index = payload.get('index')
    if isinstance(index, bool) or not isinstance(index, int):
        return _api_error('bad_request', 'index must be an integer', 400)

    pin_ids = _pwm_control_pin_ids()
    if index < 0 or index >= len(pin_ids):
        return _api_error('bad_request', f'Invalid pwm output index: {index}', 400)

    pin_id = pin_ids[index]
    output_pin = board.output_pins[pin_id]
    current_state = next((pin for pin in board.pin_status_snapshot().get('pins', []) if pin.get('id') == pin_id), {})
    logger.debug(f'Setting PWM output for pin {pin_id}-{output_pin} with payload: {payload}')

    mode = payload.get('mode')
    if mode not in ('off', 'fixed', 'dewpoint', 'target_temperature'):
        return _api_error('bad_request', 'mode is required and must be supported', 400)
    if mode in ('dewpoint', 'target_temperature') and not hasattr(board, 'set_automatic_pwm'):
        return _api_error('bad_request', 'Automatic PWM modes are not supported on CPython', 400)
    try:
        max_duty = _payload_float(payload, 'max_duty', 0.0, 1.0, required=mode != 'off')
        if mode == 'dewpoint':
            _payload_float(payload, 'dewpoint_offset', -30.0, 30.0, required=True)
            _payload_float(payload, 'min_duty', 0.0, 1.0)
            _payload_float(payload, 'ramp_offset', 0.0, 20.0)
        elif mode == 'target_temperature':
            _payload_float(payload, 'target_temperature', -50.0, 50.0, required=True)
            _payload_float(payload, 'min_duty', 0.0, 1.0)
            _payload_float(payload, 'ramp_offset', 0.0, 20.0)
    except ValueError as error:
        return _api_error('bad_request', str(error), 400)

    if mode in ('dewpoint', 'target_temperature') and not board.has_temperature_sensor(pin_id):
        return _api_error('internal_error', 'PWM output has no temperature sensor', 500)

    if mode in ('dewpoint', 'target_temperature'):
        profile = _build_startup_profile(payload, max_duty, current_state)
        try:
            board.set_automatic_pwm(pin_id, profile)
        except ValueError as error:
            return _api_error('bad_request', str(error), 400)
    elif mode == 'off':
        duty = 0.0
    else:
        if max_duty is None:
            return _api_error('bad_request', 'max_duty is required', 400)
        duty = max_duty

    if mode not in ('dewpoint', 'target_temperature'):
        if hasattr(board, 'clear_automatic_pwm'):
            board.clear_automatic_pwm(pin_id)
        if output_pin.is_pwm:
            output_pin.duty = duty
        else:
            output_pin.on = duty > 0

    if 'apply_at_startup' in payload:
        startup_profile = _build_startup_profile(payload, max_duty if mode != 'off' else 0.0, current_state)
        board.set_pwm_output_startup(pin_id, startup_profile, bool(payload.get('apply_at_startup')))

    return {'status': 'ok', **_pwm_outputs_payload()}


@app.route('/api/config/fanDuty', methods=['POST'])
async def set_fan_duty(request):
    if not board.has_fan_output():
        return _api_error('not_found', 'Fan control not supported on this hardware', 404)
    payload = request.json
    if not isinstance(payload, dict):
        return _api_error('bad_request', 'request body must be an object', 400)
    try:
        duty = _payload_float(payload, 'duty', 0.0, 1.0, required=True)
    except ValueError as error:
        return _api_error('bad_request', str(error), 400)
    if duty is None:
        return _api_error('bad_request', 'duty is required', 400)
    board.set_fan_duty(duty)
    return {'status': 'ok', 'duty': duty}


@app.route('/api/config/powerSourceType', methods=['POST'])
async def set_power_source_type(request):
    payload = request.json
    if not isinstance(payload, dict):
        return _api_error('bad_request', 'request body must be an object', 400)
    power_source_type = payload.get('powerSourceType')
    if power_source_type not in ('AC', 'lipo_3c'):
        return _api_error('bad_request', 'Invalid power source type', 400)
    board.config.power_source_type = power_source_type
    return {'status': 'ok', 'powerSourceType': power_source_type}


@app.route('/api/config/pdVoltage', methods=['POST'])
async def set_pd_voltage(request):
    return _api_error('not_found', 'USB PD control is not supported on CPython', 404)


@app.route('/api/ambient')
async def get_ambient(request):
    reading = _ambient_reading()
    if reading is not None:
        return reading
    return _api_error('internal_error', 'Ambient reading not available', 500)


@app.route('/api/power')
async def get_power(request):
    reading = _power_reading()
    if reading is not None:
        return reading
    return _api_error('internal_error', 'Power reading not available', 500)


@app.route('/api/metrics')
async def get_metrics(request):
    body = format_metrics(socket.gethostname(), _status_event_payload(), time.monotonic() - _started_at)
    return body, 200, {'Content-Type': METRICS_CONTENT_TYPE}


@app.route('/api/logs')
async def get_logs(request):
    return backlog_handler.backlog(), 200, {
        'Content-Type': 'text/plain; charset=utf-8',
        'Cache-Control': 'no-cache',
    }


@app.route('/api/events')
@with_sse
async def events(request, sse):
    queue = sse_broadcaster.subscribe()
    await sse.send(_status_event_payload(), event='status')
    try:
        while True:
            message = await queue.get()
            await sse.send(message['data'], event=message['event'])
    finally:
        sse_broadcaster.unsubscribe(queue)

async def main():
    await board.start()
    _setup_buttons()
    await board.wifi_manager.connect_stations()
    asyncio.create_task(_publish_status_events())
    asyncio.create_task(_recover_wifi_periodically())
    await app.start_server(port=server_port, debug=server_debug)


def _setup_buttons():
    loop = asyncio.get_running_loop()
    handlers = {
        pin_id: ButtonActions(loop, partial(_run_button_action, index))
        for index, pin_id in enumerate(board.button_pins)
    }
    if not handlers:
        return

    def on_button(pin_id, pressed):
        if pin_id in handlers:
            handlers[pin_id].handle(pressed)

    board.on_button(on_button)


async def _run_button_action(index: int, trigger: str):
    action = board.config.button_actions[index][trigger]
    if action == 'reconnect_wifi':
        await _reconnect_from_button()
    elif action == 'restart':
        await _restart_from_button()


async def _reconnect_from_button():
    logger.info('Button action: reconnecting WiFi')
    try:
        await board.wifi_manager.connect_stations()
    except Exception:
        logger.exception('Failed to reconnect WiFi')


async def _restart_from_button():
    logger.info('Button action: restarting')
    await asyncio.sleep(2)
    await _restart_process()


async def _recover_wifi_periodically():
    while True:
        await asyncio.sleep(_WIFI_RECOVERY_INTERVAL_S)
        try:
            await board.wifi_manager.recover()
        except Exception:
            logger.exception('WiFi recovery failed')


async def _publish_status_events():
    next_history_at = 0.0
    while True:
        status = _status_event_payload()
        if time.monotonic() >= next_history_at:
            _record_history_entry(status)
            next_history_at = time.monotonic() + _HISTORY_INTERVAL_S
        sse_broadcaster.publish('status', status)
        await asyncio.sleep(1)

if __name__ == '__main__':
    asyncio.run(main())
