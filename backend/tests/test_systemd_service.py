from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'install-systemd-service'


def _run(*args):
    return subprocess.run(['bash', str(SCRIPT), *args], capture_output=True, text=True)


def test_prints_unit_for_the_requested_user_and_paths(tmp_path):
    pinout = tmp_path / 'pinout.json'
    pinout.write_text('{}')

    result = _run('--print', '--user', 'astro', '--pinout', str(pinout), '--port', '8080',
                  '--python', sys.executable)

    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert 'User=astro' in lines
    assert f'Environment=PINOUT_CONFIG_PATH={pinout}' in lines
    assert 'Environment=PORT=8080' in lines
    assert f'ExecStart={sys.executable} main.py' in lines
    assert f'WorkingDirectory={SCRIPT.parents[1]}/backend' in lines


@pytest.mark.parametrize(('args', 'error'), [
    ([], '--user is required'),
    (['--user', 'a\nExecStartPre=/bin/true'], '--user is required'),
    (['--user', 'astro', '--port', '70000'], 'Invalid port'),
    (['--user', 'astro', '--pinout', '/nonexistent'], 'Pinout file not found'),
])
def test_rejects_invalid_options(args, error):
    result = _run('--print', '--python', sys.executable, *args)

    assert result.returncode != 0
    assert error in result.stderr
    assert result.stdout == ''
