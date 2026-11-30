"""Start the pinned Blender Lab stdio server from a private, shared cache."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parent.parent
BUNDLE = ROOT / 'vendor' / 'blender-1.0.3.mcpb'
DIGEST = 'd6fe04dd17767f7c7fb452142f1f0e6787db575db49f3976a166142683b5b97e'


def cache_directory():
    override = os.environ.get('BLENDER_ENGINEERING_CACHE')
    if override:
        base = Path(override).expanduser().resolve()
    elif os.name == 'nt':
        base = Path(os.environ['LOCALAPPDATA']) / 'blender-engineering'
    else:
        base = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'blender-engineering'
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return base


def runtime_directory(base):
    target = base / (DIGEST + '-windows1' if os.name == 'nt' else DIGEST)
    with BUNDLE.open('rb') as stream:
        if hashlib.sha256(stream.read()).hexdigest() != DIGEST:
            raise ValueError('Blender Lab bundle does not match the pinned SHA-256')
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=base) as stage:
                extracted = Path(stage) / 'runtime'
                stream.seek(0)
                with zipfile.ZipFile(stream) as bundle:
                    bundle.extractall(extracted)
                if os.name == 'nt':
                    # An offline Blender child must not inherit its host's MCP
                    # input pipe. Apply only to the pinned release's CLI runner.
                    cli = extracted / 'blmcp' / 'tools_helpers' / 'blender_cli.py'
                    source = cli.read_text(encoding='utf-8')
                    marker = '            capture_output=True,'
                    if source.count(marker) != 1:
                        raise ValueError('Unexpected Blender Lab CLI runner source')
                    cli.write_text(source.replace(marker, '            stdin=subprocess.DEVNULL,\n' + marker),
                                   encoding='utf-8')
                try:
                    extracted.rename(target)
                except OSError:
                    if not target.is_dir():
                        raise
    return target


def windows_blender_path():
    """Resolve the .blend association installed by Blender's Windows installer."""
    import re
    import winreg

    try:
        file_type = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, '.blend')
        command = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, file_type + r'\shell\open\command')
    except OSError:
        return None
    match = re.match(r'^"([^"]+)"', command)
    if match:
        executable = Path(match[1]).with_name('blender.exe')
        if executable.is_file():
            return str(executable)
    return None


def main():
    uv = shutil.which('uv')
    if not uv:
        raise RuntimeError('Install uv and make it available to this client on PATH')
    base = cache_directory()
    runtime = runtime_directory(base)
    os.chdir(runtime)
    # The upstream command uses a project-local environment. uv synchronizes it
    # under its own lock when multiple clients start at the same time.
    env = os.environ.copy()
    settings_path = base / 'settings.json'
    if settings_path.is_file():
        settings = json.loads(settings_path.read_text(encoding='utf-8-sig'))
        if not isinstance(settings, dict) or set(settings) - {'blender_path', 'port'}:
            raise ValueError(f'Expected optional blender_path and port in {settings_path}')
        if 'port' in settings:
            port = settings['port']
            if type(port) is not int or not 1 <= port <= 65535:
                raise ValueError('port must be an integer from 1 through 65535')
            env.setdefault('BLENDER_MCP_PORT', str(port))
        if 'blender_path' in settings:
            executable = Path(settings['blender_path'])
            if not executable.is_absolute() or not executable.is_file():
                raise ValueError('blender_path must point to an existing absolute Blender executable')
            env.setdefault('BLENDER_PATH', str(executable))
    if os.name == 'nt' and not env.get('BLENDER_PATH'):
        executable = shutil.which('blender') or windows_blender_path()
        if executable:
            env['BLENDER_PATH'] = executable
    env['UV_PROJECT_ENVIRONMENT'] = str(runtime / '.venv')
    args = [uv, 'run', '--project', str(runtime), 'blender-mcp']
    if os.name == 'nt':
        # Windows exec spawns a new process and exits the original process.
        # VS Code tracks the original PID, so keep it alive until uv exits.
        return subprocess.call(args, env=env)
    os.execve(uv, args, env)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        sys.exit(f'Blender Engineering: {error}')
