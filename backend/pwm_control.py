import math


def automatic_duty(profile, temperature, ambient):
    """Return a regulated duty, or None when the profile or sensors are unsafe."""
    try:
        mode = profile['mode']
        maximum = float(profile['max_duty'])
        minimum = float(profile.get('min_duty', 0))
        ramp = float(profile.get('ramp_offset', 0))
        if not all(math.isfinite(v) for v in (maximum, minimum, ramp)):
            return None
        if not 0 <= minimum <= maximum <= 1 or not 0 <= ramp <= 20:
            return None
        if temperature is None or not math.isfinite(temperature) or temperature < -50:
            return None
        if mode == 'target_temperature':
            target = float(profile['target_temperature'])
            if not -50 <= target <= 50:
                return None
        elif mode == 'dewpoint':
            offset = float(profile['dewpoint_offset'])
            if not -30 <= offset <= 30 or not ambient or ambient.get('dewpoint') is None:
                return None
            target = float(ambient['dewpoint']) + offset
        else:
            return None
        if not math.isfinite(target):
            return None
        if temperature >= target:
            return 0.0
        factor = min(1.0, (target - temperature) / ramp) if ramp else 1.0
        return minimum + factor * (maximum - minimum)
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
