import gzip
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / 'esp32' / 'extra_script.py'


class _Environment:
    def AddPreAction(self, _target, action):
        self.action = action


def _load_script():
    env = _Environment()
    namespace = {'env': env, 'Import': lambda _name: None}
    exec(compile(SCRIPT.read_text(), str(SCRIPT), 'exec'), namespace)
    return env


def test_filesystem_packaging_preserves_all_frontend_asset_paths(monkeypatch, tmp_path):
    firmware = tmp_path / 'esp32'
    frontend = tmp_path / 'frontend'
    assets = frontend / 'build' / 'assets'
    assets.mkdir(parents=True)
    firmware.mkdir()
    (frontend / 'build' / 'index.html').write_text('<html></html>')
    (assets / 'index-123.js').write_text('app')
    (assets / 'darkly.min.css').write_text('theme')
    (assets / 'site_logo_mid.png').write_bytes(b'logo')
    monkeypatch.chdir(firmware)
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kwargs: calls.append((args, kwargs)))

    env = _load_script()
    env.action(None, None, env)

    assert calls == [((['npm', 'run', 'build'],), {'cwd': '../frontend', 'check': True})]
    for relative, expected in {
        'index.html': b'<html></html>',
        'assets/index-123.js': b'app',
        'assets/darkly.min.css': b'theme',
        'assets/site_logo_mid.png': b'logo',
    }.items():
        with gzip.open(firmware / 'data' / 'web' / (relative + '.gz'), 'rb') as asset:
            assert asset.read() == expected


def test_failed_frontend_build_preserves_previous_filesystem(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    old_asset = tmp_path / 'data' / 'web' / 'index.html.gz'
    old_asset.parent.mkdir(parents=True)
    old_asset.write_bytes(b'old')

    def fail_build(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, 'npm')

    monkeypatch.setattr(subprocess, 'run', fail_build)
    env = _load_script()
    with pytest.raises(subprocess.CalledProcessError):
        env.action(None, None, env)
    assert old_asset.read_bytes() == b'old'
