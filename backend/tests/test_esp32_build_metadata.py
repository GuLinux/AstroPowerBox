import re
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / 'esp32' / 'build_metadata.py'


class Environment:
    def __init__(self, project_dir, build_dir):
        self.values = {'$PROJECT_DIR': str(project_dir), '$BUILD_DIR': str(build_dir),
                       '$PIOENV': 'esp32_s3_wroom_n8r2'}
        self.include_dirs = None

    def subst(self, value):
        return self.values[value]

    def Append(self, *, CPPPATH):
        self.include_dirs = CPPPATH


@pytest.mark.parametrize(('status', 'dirty'), [('', 0), (' M esp32/src/main.cpp\n', 1),
                                              ('?? new-file.cpp\n', 1), (None, -1)])
def test_generated_build_metadata_tracks_git_state(monkeypatch, tmp_path, status, dirty):
    calls = []

    def git(command, **_kwargs):
        calls.append(command)
        if command[3] == 'rev-parse':
            return 'a' * 40 + '\n'
        if status is None:
            raise subprocess.CalledProcessError(1, command)
        return status

    monkeypatch.setattr(subprocess, 'check_output', git)
    env = Environment(tmp_path, tmp_path / 'build')
    namespace = {'env': env, 'Import': lambda _name: None}
    exec(compile(SCRIPT.read_text(), str(SCRIPT), 'exec'), namespace)
    header = (tmp_path / 'build' / 'generated' / 'apb_build_metadata.h').read_text()

    assert f'#define APB_BUILD_GIT_COMMIT "{"a" * 40}"' in header
    assert f'#define APB_BUILD_GIT_DIRTY {dirty}' in header
    assert '#define APB_BUILD_ENVIRONMENT "esp32_s3_wroom_n8r2"' in header
    assert re.search(r'APB_BUILD_TIMESTAMP "\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"', header)
    assert env.include_dirs == [str(tmp_path / 'build' / 'generated')]
    assert '--untracked-files=normal' in calls[1]


def test_generated_build_metadata_handles_missing_git(monkeypatch, tmp_path):
    def missing_git(*_args, **_kwargs):
        raise FileNotFoundError('git')

    monkeypatch.setattr(subprocess, 'check_output', missing_git)
    env = Environment(tmp_path, tmp_path / 'build')
    namespace = {'env': env, 'Import': lambda _name: None}
    exec(compile(SCRIPT.read_text(), str(SCRIPT), 'exec'), namespace)
    header = (tmp_path / 'build' / 'generated' / 'apb_build_metadata.h').read_text()
    assert '#define APB_BUILD_GIT_COMMIT ""' in header
    assert '#define APB_BUILD_GIT_DIRTY -1' in header
