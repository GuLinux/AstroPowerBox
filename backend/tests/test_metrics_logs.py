import logging

from log_buffer import BACKLOG_LINES, BacklogHandler
from metrics import format_metrics


def test_metrics_use_firmware_names_and_omit_missing_readings():
    status = {
        'power': {'busVoltage': 12.0, 'current': None, 'power': None},
        'ambient': {'temperature': None, 'humidity': None, 'dewpoint': None},
        'pwmOutputs': [{
            'mode': 'target_temperature', 'max_duty': 1.0, 'duty': 0.5, 'active': True,
            'temperature': 21.5, 'target_temperature': 25.0, 'dewpoint_offset': None,
        }],
    }

    lines = format_metrics('my"host', status, 12).splitlines()

    assert 'powermonitor {source="my\\"host",unit="V",field="voltage"} 12.000000' in lines
    assert 'pwmOutput {source="my\\"host",field="active",index="0",mode="target_temperature"} 1.000000' in lines
    assert lines.count('# TYPE pwmOutput gauge') == 1
    assert 'uptime {source="my\\"host"} 12.000000' in lines
    assert not any(name in line for line in lines for name in ('"current"', 'ambient', 'dewpoint'))


def test_log_backlog_keeps_only_latest_records_and_is_not_consumed():
    handler = BacklogHandler()
    logger = logging.getLogger('test_log_backlog')
    logger.addHandler(handler)
    for index in range(BACKLOG_LINES + 2):
        logger.warning('message %d', index)
    logger.removeHandler(handler)

    lines = handler.backlog().splitlines()

    assert len(lines) == BACKLOG_LINES
    assert lines[0].endswith('message 2')
    assert lines[-1].endswith(f'message {BACKLOG_LINES + 1}')
    assert handler.backlog().splitlines() == lines
