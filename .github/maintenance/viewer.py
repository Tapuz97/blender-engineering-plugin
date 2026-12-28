"""Refresh exact compatible viewer dependencies, then rebuild and check the package."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen

NPM = shutil.which('npm')
VERSION_FILES = [
    'plugin.json', '.codex-plugin/plugin.json', '.claude-plugin/plugin.json',
    '.cursor-plugin/plugin.json', 'gemini-extension.json',
    '.claude-plugin/marketplace.json', 'app/src/bridge.ts', 'README.md',
    'skills/blender-setup/references/runtime.md',
]


def read(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


def run(*args):
    subprocess.run([NPM, *args, '--no-audit', '--no-fund', '--ignore-scripts'], cwd='app', check=True)


def version(v):
    if not re.fullmatch(r'\d+\.\d+\.\d+', v):
        raise ValueError('Expected exact stable version: '+v)
    return tuple(map(int, v.split('.')))


def candidate(item):
    name, pin = item
    current = version(pin)
    url = 'https://registry.npmjs.org/' + name.replace('/', '%2f')
    with urlopen(Request(url, headers={'Accept': 'application/vnd.npm.install-v1+json'}), timeout=60) as response:
        data = json.load(response)
    if data['name'] != name:
        raise ValueError(name)
    latest = version(data['dist-tags']['latest'])
    scope = 1 if current[0] else 2 if current[1] else 3
    if latest[:scope] > current[:scope]:
        print(f'::warning::{name} has a newer incompatible release line. Review manually.')
    compatible = [v for v, meta in data['versions'].items()
                  if re.fullmatch(r'\d+\.\d+\.\d+', v) and not meta.get('deprecated')
                  and current < version(v) <= latest and version(v)[:scope] == current[:scope]]
    if compatible:
        new = max(compatible, key=version)
        print(name, pin, '->', new)
        return name+'@'+new


def refresh(app):
    deps = app['dependencies'] | app['devDependencies']
    with ThreadPoolExecutor(4) as pool:
        targets = list(filter(None, pool.map(candidate, deps.items())))
    if not targets:
        print('No compatible dependency updates')
        return
    run('install', '--package-lock-only', '--save-exact', *targets)
    updated = read('app/package.json')
    for section in ['dependencies', 'devDependencies']:
        if updated[section].keys() != app[section].keys():
            raise ValueError('Dependency group changed: '+section)
    old = app['version']
    major, minor, patch = version(old)
    new = f'{major}.{minor}.{patch+1}'
    for file in VERSION_FILES + ['app/package.json', 'app/package-lock.json']:
        path = Path(file)
        text = path.read_text(encoding='utf8')
        if file == 'app/package-lock.json':
            lock = json.loads(text)
            lock['version'] = lock['packages']['']['version'] = new
            text = json.dumps(lock, ensure_ascii=False, indent=2)+'\n'
        else:
            if text.count(old) != 1:
                raise ValueError('Review version reference in '+file)
            text = text.replace(old,new)
        path.write_bytes(text.encode())


def check():
    app = read('app/package.json')
    lock = read('app/package-lock.json')
    current = app['version']
    version(current)
    assert current == lock['version'] == lock['packages']['']['version']
    for file in VERSION_FILES:
        assert current in Path(file).read_text(encoding='utf8'), file
    for section in ('dependencies', 'devDependencies'):
        assert app[section] == lock['packages'][''][section]
        for name, pin in app[section].items():
            version(pin)
            assert lock['packages']['node_modules/'+name]['version'] == pin
    for name, package in lock['packages'].items():
        if name:
            assert package['resolved'].startswith('https://registry.npmjs.org/'), name
            assert package['integrity'].startswith('sha512-'), name
    subprocess.run([sys.executable, '-B', 'tests/check_manifests.py'], check=True)
    print('Validated plugin', current, flush=True)
    run('ci')
    subprocess.run([NPM,'run','build'],cwd='app',check=True)
    viewer = Path('app/dist/index.html').read_text(encoding='utf8')
    assert '<template id="licenses">' in viewer and current in viewer
    for test in ['check_workspace_browser', 'check_startup_recovery', 'check_interactive_activity']:
        subprocess.run([sys.executable, '-B', 'tests/'+test+'.py'], check=True)


if __name__ == '__main__':
    if '--refresh' in sys.argv:
        refresh(read('app/package.json'))
    check()
