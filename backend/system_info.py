from pathlib import Path


_CPU_MAX_FREQ_PATH = Path('/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq')


def cpu_max_frequency_mhz():
    try:
        khz = int(_CPU_MAX_FREQ_PATH.read_text().strip())
        return khz / 1000 if khz > 0 else None
    except (OSError, UnicodeError, ValueError, OverflowError):
        return None
