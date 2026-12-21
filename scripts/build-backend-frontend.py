#!/usr/bin/env python3
import shutil
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def build(frontend: Path, static: Path) -> None:
    if static.is_symlink():
        raise RuntimeError(f'Static directory must not be a symlink: {static}')

    with tempfile.TemporaryDirectory(prefix='astropowerbox-frontend-') as temporary:
        output = Path(temporary) / 'build'
        subprocess.run(
            ['npm', 'install'],
            cwd=frontend,
            check=True,
        )

        subprocess.run(
            ['npm', 'run', 'build', '--', '--outDir', str(output)],
            cwd=frontend,
            check=True,
        )
        if not (output / 'index.html').is_file() or not (output / 'assets').is_dir():
            raise RuntimeError('Frontend build is missing index.html or assets')

        for source in sorted(output.rglob('*')):
            if not source.is_file():
                continue
            relative = source.relative_to(output)
            target = static
            for part in relative.parts:
                target = target / part
                if target.is_symlink():
                    raise RuntimeError(f'Refusing to overwrite symlink: {target}')
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            if not source.with_name(source.name + '.gz').exists():
                target.with_name(target.name + '.gz').unlink(missing_ok=True)

    print(f'Frontend installed in {static}')


if __name__ == '__main__':
    build(ROOT / 'frontend', ROOT / 'backend' / 'static')
