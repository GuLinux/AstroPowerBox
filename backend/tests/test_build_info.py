import subprocess

import pytest

import build_info


@pytest.mark.parametrize(('status', 'dirty'), [('', False), (' M backend/main.py', True), (None, None)])
def test_git_metadata_uses_checkout_commit_time_and_worktree(monkeypatch, tmp_path, status, dirty):
    monkeypatch.setattr(build_info, '_REPOSITORY_ROOT', tmp_path)
    calls = []

    def git(*args):
        calls.append(args)
        if args == ('rev-parse', '--show-toplevel'):
            return str(tmp_path)
        if args == ('rev-parse', '--verify', 'HEAD'):
            return 'a' * 40
        if args == ('show', '-s', '--format=%ct', 'a' * 40):
            return '0'
        return status

    monkeypatch.setattr(build_info, '_git_output', git)
    assert build_info.git_metadata() == {
        'timestamp': '1970-01-01T00:00:00Z',
        'gitCommit': 'a' * 40,
        'gitDirty': dirty,
    }
    assert calls[-1] == ('status', '--porcelain', '--untracked-files=normal',
                         '--ignore-submodules=none')


def test_git_metadata_does_not_use_parent_repository(monkeypatch, tmp_path):
    monkeypatch.setattr(build_info, '_REPOSITORY_ROOT', tmp_path / 'installed')
    monkeypatch.setattr(build_info, '_git_output', lambda *_args: str(tmp_path))

    assert build_info.git_metadata() == {
        'timestamp': None, 'gitCommit': None, 'gitDirty': None,
    }


@pytest.mark.parametrize('error', [FileNotFoundError(), subprocess.TimeoutExpired('git', 2)])
def test_git_metadata_handles_unavailable_git(monkeypatch, error):
    def fail(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(subprocess, 'check_output', fail)
    assert build_info.git_metadata() == {
        'timestamp': None, 'gitCommit': None, 'gitDirty': None,
    }


def test_git_metadata_retains_commit_if_timestamp_is_invalid(monkeypatch, tmp_path):
    monkeypatch.setattr(build_info, '_REPOSITORY_ROOT', tmp_path)
    output = iter([str(tmp_path), 'b' * 40, 'invalid', ''])
    monkeypatch.setattr(build_info, '_git_output', lambda *_args: next(output))
    assert build_info.git_metadata() == {
        'timestamp': None, 'gitCommit': 'b' * 40, 'gitDirty': False,
    }
