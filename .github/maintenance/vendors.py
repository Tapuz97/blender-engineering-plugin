"""Check binary pins locally and compare official releases without executing downloads."""
import hashlib
import io
import json
from pathlib import Path
import re
import sys
from urllib.request import urlopen
from zipfile import ZipFile

BLENDER = '1.0.3'
WEBVIEW = '1.0.4402.50'
CLIENT = 'd6fe04dd17767f7c7fb452142f1f0e6787db575db49f3976a166142683b5b97e'
ADDON = 'a7a9da816192502e5a0a202a396444e266b47d8fc4f74ad4698048bd43040707'
DLLS = {
    'arm64': 'd5f5467191f52532241655de80558723eb6301c4bc6277cb3b4c5589eda9e8f6',
    'x64': 'aab9cedc175f7c4173a864e4d8b5708ccde7a2bd5fd07ea7365e85944e6aaff3',
    'x86': '7782c66ae298078f23ac495e3a764b893c2188ee2d228504d1162c46349a2516',
}


def verify(data, digest, label):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'Unexpected bytes for {label}. Inspect the release before replacing files.')
    print('Verified', label)


def fetch(url):
    with urlopen(url, timeout=60) as response:
        return response.read()


def compare(name, current, versions):
    def key(value):
        return tuple(map(int, value.split('.')))
    latest = max(versions, key=key)
    print(name, 'pinned', current, 'upstream', latest)
    if key(latest) > key(current):
        print(f'::warning::{name} {latest} available. Review compatibility and signatures manually. Keeping {current}.')


def blender():
    api = 'https://projects.blender.org/api/v1/repos/lab/blender_mcp/releases'
    releases = json.loads(fetch(api + '?limit=30'))
    compare('Blender Lab', BLENDER, [r['tag_name'][1:] for r in releases
        if not r['prerelease'] and not r['draft'] and re.fullmatch(r'v\d+\.\d+\.\d+', r['tag_name'])])
    base = f'https://projects.blender.org/lab/blender_mcp/releases/download/v{BLENDER}/'
    for name, digest in [(f'blender-{BLENDER}.mcpb', CLIENT), (f'mcp-{BLENDER}.zip', ADDON)]:
        verify(fetch(base + name), digest, name)


def webview():
    base = 'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/'
    versions = json.loads(fetch(base + 'index.json'))['versions']
    compare('WebView2 SDK', WEBVIEW, [v for v in versions if re.fullmatch(r'\d+\.\d+\.\d+\.\d+', v)])
    data = fetch(base + f'{WEBVIEW}/microsoft.web.webview2.{WEBVIEW}.nupkg')
    with ZipFile(io.BytesIO(data)) as archive:
        for arch, digest in DLLS.items():
            verify(archive.read(f'runtimes/win-{arch}/native/WebView2Loader.dll'), digest, 'NuGet '+arch)


if __name__ == '__main__':
    verify(Path(f'vendor/blender-{BLENDER}.mcpb').read_bytes(), CLIENT, 'local Blender Lab bundle')
    for arch, digest in DLLS.items():
        verify(Path(f'vendor/webview2/{arch}/WebView2Loader.dll').read_bytes(), digest, 'local '+arch)
    if '--online' in sys.argv:
        failures = []
        for check in (blender, webview):
            try:
                check()
            except Exception as error:
                failures.append(f'{check.__name__}: {error}')
        if failures:
            raise SystemExit('\n'.join(failures))
