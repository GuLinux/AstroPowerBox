import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def git_output(project_dir, *args):
    try:
        return subprocess.check_output(
            ['git', '-C', str(project_dir), *args],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def write_build_metadata(project_dir, build_dir, environment):
    commit = git_output(project_dir, 'rev-parse', '--verify', 'HEAD')
    status = git_output(project_dir, 'status', '--porcelain', '--untracked-files=normal',
                        '--ignore-submodules=none') if commit else None
    dirty = -1 if status is None else int(bool(status))
    timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    directory = Path(build_dir) / 'generated'
    directory.mkdir(parents=True, exist_ok=True)
    header = directory / 'apb_build_metadata.h'
    header.write_text(
        '#pragma once\n'
        f'#define APB_BUILD_TIMESTAMP {json.dumps(timestamp)}\n'
        f'#define APB_BUILD_ENVIRONMENT {json.dumps(environment)}\n'
        f'#define APB_BUILD_GIT_COMMIT {json.dumps(commit or "")}\n'
        f'#define APB_BUILD_GIT_DIRTY {dirty}\n',
        encoding='utf-8',
    )
    return directory


Import('env')
env.Append(CPPPATH=[str(write_build_metadata(
    env.subst('$PROJECT_DIR'), env.subst('$BUILD_DIR'), env.subst('$PIOENV')
))])
