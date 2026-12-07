Import('env')
import os 
import gzip
import subprocess
import shutil

def gzip_all():
    for root, _, files in os.walk('data/web'):
        for name in files:
            path = os.path.join(root, name)
            with open(path, 'rb') as source, gzip.open(path + '.gz', 'wb', compresslevel=9) as target:
                shutil.copyfileobj(source, target)
            os.remove(path)

def before_build_filesystem(source, target, env):
    print('Building react app')
    subprocess.run(['npm', 'run', 'build'], cwd='../frontend', check=True)
    print('Replacing filesystem web assets')
    if os.path.isdir('data/web'):
        shutil.rmtree('data/web')
    shutil.copytree('../frontend/build', os.path.join('data', 'web'))

    print('[OK]\n')
    print('Compressing all files in /data')
    gzip_all()
    print('[OK]')



env.AddPreAction('$BUILD_DIR/littlefs.bin', before_build_filesystem)

