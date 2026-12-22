import math

import pytest

from pwm_control import automatic_duty


PROFILE = {
    'mode': 'target_temperature',
    'target_temperature': 20.0,
    'max_duty': 0.8,
    'min_duty': 0.2,
    'ramp_offset': 4.0,
}


@pytest.mark.parametrize(('temperature', 'expected'), [
    (10.0, 0.8),
    (18.0, 0.5),
    (19.9, 0.215),
    (20.0, 0.0),
    (21.0, 0.0),
])
def test_target_temperature_regulates_with_bounded_ramp(temperature, expected):
    assert automatic_duty(PROFILE, temperature, None) == pytest.approx(expected)


def test_dewpoint_mode_uses_ambient_reading_and_offset():
    profile = {**PROFILE, 'mode': 'dewpoint', 'dewpoint_offset': 2.0}
    assert automatic_duty(profile, 10.0, {'dewpoint': 10.0}) == pytest.approx(0.5)
    assert automatic_duty(profile, 10.0, None) is None
    assert automatic_duty(profile, 10.0, {'dewpoint': None}) is None


@pytest.mark.parametrize(('profile', 'temperature'), [
    (PROFILE, None),
    (PROFILE, math.nan),
    (PROFILE, -51),
    ({**PROFILE, 'max_duty': 0.1}, 10),
    ({**PROFILE, 'ramp_offset': math.nan}, 10),
    ({**PROFILE, 'target_temperature': 100}, 10),
    ({**PROFILE, 'mode': 'unknown'}, 10),
])
def test_invalid_profile_or_temperature_is_unavailable(profile, temperature):
    assert automatic_duty(profile, temperature, None) is None
