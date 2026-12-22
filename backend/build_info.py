import subprocess
from datetime import datetime, timezone
from pathlib import Path


_REPOSITORY_ROOT = Path(__file__).resolve().parent.parent


def _git_output(*args):
    try:
        return subprocess.check_output(
            ['git', '-C', str(_REPOSITORY_ROOT), *args],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def git_metadata():
    metadata = {'timestamp': None, 'gitCommit': None, 'gitDirty': None}
    root = _git_output('rev-parse', '--show-toplevel')
    if not root or Path(root).resolve() != _REPOSITORY_ROOT:
        return metadata

    commit = _git_output('rev-parse', '--verify', 'HEAD')
    if not commit:
        return metadata
    metadata['gitCommit'] = commit
    timestamp = _git_output('show', '-s', '--format=%ct', commit)
    if timestamp is not None:
        try:
            metadata['timestamp'] = datetime.fromtimestamp(
                int(timestamp), timezone.utc
            ).isoformat(timespec='seconds').replace('+00:00', 'Z')
        except (ValueError, OverflowError, OSError):
            pass
    status = _git_output('status', '--porcelain', '--untracked-files=normal',
                         '--ignore-submodules=none')
    if status is not None:
        metadata['gitDirty'] = bool(status)
    return metadata
