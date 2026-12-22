import pytest

import system_info


@pytest.mark.parametrize(('value', 'expected'), [
    ('1800000\n', 1800.0),
    ('1234567\n', 1234.567),
    ('0', None),
    ('-1000', None),
    ('not-a-frequency', None),
    ('', None),
])
def test_cpu_max_frequency_converts_khz_and_rejects_invalid_values(monkeypatch, tmp_path, value, expected):
    frequency_file = tmp_path / 'cpuinfo_max_freq'
    frequency_file.write_text(value)
    monkeypatch.setattr(system_info, '_CPU_MAX_FREQ_PATH', frequency_file)

    assert system_info.cpu_max_frequency_mhz() == expected


def test_cpu_max_frequency_unavailable_when_sysfs_file_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(system_info, '_CPU_MAX_FREQ_PATH', tmp_path / 'missing')

    assert system_info.cpu_max_frequency_mhz() is None


def test_cpu_max_frequency_unavailable_when_sysfs_file_cannot_be_read(monkeypatch, tmp_path):
    monkeypatch.setattr(system_info, '_CPU_MAX_FREQ_PATH', tmp_path)

    assert system_info.cpu_max_frequency_mhz() is None
