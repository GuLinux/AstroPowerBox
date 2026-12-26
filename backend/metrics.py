"""Prometheus output using the metric names and labels of the ESP32 firmware."""

CONTENT_TYPE = 'text/plain; version=0.0.4'


def _escape(value) -> str:
    return str(value).replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')


def format_metrics(source: str, status: dict, uptime: float) -> str:
    metrics: dict[str, list[str]] = {}

    def gauge(name, value, **labels):
        if value is None:
            return
        rendered = ','.join(f'{key}="{_escape(item)}"' for key, item in {'source': source, **labels}.items())
        metrics.setdefault(name, []).append(f'{name} {{{rendered}}} {float(value):f}')

    power = status.get('power') or {}
    gauge('powermonitor', power.get('busVoltage'), unit='V', field='voltage')
    gauge('powermonitor', power.get('current'), unit='A', field='current')
    gauge('powermonitor', power.get('power'), unit='W', field='power')

    ambient = status.get('ambient') or {}
    gauge('ambient', ambient.get('temperature'), unit='°C', field='temperature')
    gauge('ambient', ambient.get('humidity'), unit='%', field='humidity')
    gauge('ambient', ambient.get('dewpoint'), unit='°C', field='dewpoint')

    for index, output in enumerate(status.get('pwmOutputs', [])):
        labels = {'index': index, 'mode': output['mode']}
        gauge('pwmOutput', output.get('max_duty'), field='maxDuty', **labels)
        gauge('pwmOutput', output.get('duty'), field='duty', **labels)
        gauge('pwmOutput', output.get('active'), field='active', **labels)
        gauge('pwmOutput', output.get('temperature'), unit='°C', field='temperature', **labels)
        gauge('pwmOutput_target_temperature', output.get('target_temperature'),
              field='target_temperature', unit='°C', **labels)
        gauge('pwmOutput_dewpoint_offset', output.get('dewpoint_offset'),
              field='dewpoint_offset', unit='°C', **labels)

    gauge('uptime', uptime)

    lines = []
    for name, samples in metrics.items():
        lines.append(f'# TYPE {name} gauge')
        lines.extend(samples)
    return '\n'.join(lines) + '\n'
