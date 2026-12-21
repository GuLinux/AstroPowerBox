import os
from pathlib import Path
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'install-gpio-udev-rule'


@pytest.fixture
def installer_env(tmp_path):
    commands = tmp_path / 'bin'
    commands.mkdir()
    stubs = {
        'id': 'echo 0',
        'getent': '[ "$1" = group ] && [ "$2" != missing ]',
        'install': '/bin/cp "$3" "$TEST_RULE"; echo "install $4" >> "$TEST_LOG"',
        'udevadm': 'echo "$*" >> "$TEST_LOG"',
    }
    for name, body in stubs.items():
        stub = commands / name
        stub.write_text(f'#!/bin/sh\n{body}\n')
        stub.chmod(0o755)
    return {
        **os.environ,
        'PATH': f'{commands}:{os.environ["PATH"]}',
        'TMPDIR': str(tmp_path),
        'TEST_RULE': str(tmp_path / 'rule'),
        'TEST_LOG': str(tmp_path / 'log'),
    }


@pytest.mark.parametrize(('args', 'group'), [([], 'gpio'), (['--group', 'dialout'], 'dialout')])
def test_installer_generates_and_applies_group_rule(installer_env, args, group):
    result = subprocess.run(['bash', str(SCRIPT), *args], env=installer_env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

    assert Path(installer_env['TEST_RULE']).read_text() == (
        f'SUBSYSTEM=="gpio", KERNEL=="gpiochip*", GROUP="{group}", MODE="0660"\n'
    )
    assert Path(installer_env['TEST_LOG']).read_text().splitlines() == [
        'install /etc/udev/rules.d/99-astropowerbox-gpio.rules',
        'control --reload-rules',
        'trigger --action=change --subsystem-match=gpio --sysname-match=gpiochip*',
        'settle',
    ]


@pytest.mark.parametrize(('group', 'error'), [('missing', 'does not exist'), ('gpio", MODE="0666', 'Invalid group name')])
def test_installer_rejects_bad_groups_without_installing(installer_env, group, error):
    result = subprocess.run(
        ['bash', str(SCRIPT), '--group', group], env=installer_env, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert error in result.stderr
    assert not Path(installer_env['TEST_RULE']).exists()
    assert not Path(installer_env['TEST_LOG']).exists()
