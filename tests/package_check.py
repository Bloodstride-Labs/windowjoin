"""Build a local tarball and exercise only its installed files. No registry access."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / '.'
npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
if not npm:
    raise RuntimeError('Install npm and Node.js 22 or newer')


def execute(args, folder):
    result = subprocess.run(args, cwd=folder, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(result.stderr + result.stdout)
    return result.stdout


with tempfile.TemporaryDirectory() as directory:
    tmp = Path(directory)
    package = json.loads((PACKAGE / 'package.json').read_text(encoding='utf8'))
    meta, = json.loads(execute([npm, 'pack', '--ignore-scripts', '--offline',
                                '--json', '--pack-destination', str(tmp)], PACKAGE))
    artifact = tmp / meta['filename']
    if not artifact.is_file() or not any(f['path'].endswith('.wasm') for f in meta['files']):
        raise RuntimeError('Missing package or WebAssembly build')
    app = tmp / 'consumer'
    app.mkdir()
    (app / 'package.json').write_text('{"private":true,"type":"module"}', encoding='utf8')
    execute([npm, 'install', '--offline', '--no-fund', '--no-audit', '--ignore-scripts',
             '--no-package-lock', str(artifact)], app)
    shutil.copyfile(ROOT / 'tests' / 'consumer.mjs', app / 'consumer.mjs')
    execute(['node', 'consumer.mjs'], app)
    print(package['name'], meta['version'], len(meta['files']), 'packaged files verified offline')
