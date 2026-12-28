"""Run blender-10x-mcp over stdio with or without the Blender Engineering plugin."""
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
SERVER_NAME = 'blender-10x-mcp'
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


def read_settings(base):
    settings_path = base / 'settings.json'
    if not settings_path.is_file():
        return {}
    settings = json.loads(settings_path.read_text(encoding='utf-8-sig'))
    keys = {'blender_path', 'port', 'mode', 'headless_port'}
    if not isinstance(settings, dict) or set(settings) - keys:
        raise ValueError(f'Expected {", ".join(sorted(keys))} as optional keys in {settings_path}')
    for key in ('port', 'headless_port'):
        if key in settings and (type(settings[key]) is not int or not 1 <= settings[key] <= 65535):
            raise ValueError(f'{key} must be an integer from 1 through 65535')
    if 'blender_path' in settings:
        path = settings['blender_path']
        if not isinstance(path, str) or not Path(path).is_absolute() or not Path(path).is_file():
            raise ValueError('blender_path must point to an existing absolute Blender executable')
    return settings


def blender_executable(settings):
    return (os.environ.get('BLENDER_PATH') or settings.get('blender_path')
            or shutil.which('blender') or (windows_blender_path() if os.name == 'nt' else None))


def headless_options(base, settings=None):
    if settings is None:
        settings = read_settings(base)
    port = int(os.environ.get('BLENDER_ENGINEERING_HEADLESS_PORT', settings.get('headless_port', 9877)))
    if not 1 <= port <= 65535:
        raise ValueError('Headless port must be an integer from 1 through 65535')
    if port == int(os.environ.get('BLENDER_MCP_PORT', settings.get('port', 9876))):
        raise ValueError('Choose a headless_port distinct from the interactive Blender port')
    executable = blender_executable(settings)
    if not executable:
        raise RuntimeError('Set blender_path in settings.json to the installed Blender executable')
    return executable, port


def serve():
    """Register all tools before asking Blender to start or connect."""
    import importlib
    import pkgutil
    from contextvars import ContextVar
    from importlib.resources import files

    import blmcp.tools
    from blmcp.tools_helpers import connection
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    import yaml
    from interactive_activity import send_observed
    from session_control import SessionControl
    from workspace_app import register_workspace

    control = SessionControl(cache_directory())
    tool_name = ContextVar('blender_engineering_tool', default='')
    send_endpoint = ContextVar('blender_engineering_endpoint')

    class EngineeringServer(FastMCP):
        async def list_tools(self):
            # A view can request geometry or change mode, never execute user Python.
            tools = await super().list_tools()
            for tool in tools:
                if not (tool.meta or {}).get("ui"):
                    tool.meta = {**(tool.meta or {}), "ui": {"visibility": ["model"]}}
            return tools

        async def call_tool(self, name, arguments):
            token = tool_name.set(name)
            try:
                return await super().call_tool(name, arguments)
            finally:
                tool_name.reset(token)
    # The pinned upstream sender consults this function inside each send.
    # Use the same endpoint for the socket and the local activity log even
    # when concurrent calls select a different session.
    connection.get_connection_params = send_endpoint.get
    upstream_send = connection.send_code

    def send_with_recovery(code, strict_json):
        name = tool_name.get()
        if name.isidentifier():
            code = f'# Blender Engineering: {name}\n' + code
        endpoint = control.connection_params()
        token = send_endpoint.set(endpoint)
        try:
            return send_observed(upstream_send, control.base, endpoint, name, code, strict_json)
        except ConnectionError as error:
            raise ConnectionError(
                f'{error} Inspect get_blender_session_status, then call start_blender_session '
                'to open or reconnect Blender. Verify the scene before retrying an edit.'
            ) from error
        finally:
            send_endpoint.reset(token)

    connection.send_code = send_with_recovery
    prompts = yaml.safe_load(files('blmcp').joinpath('data', 'prompts.yml').read_text(encoding='utf-8'))
    recovery = ('Use headless Blender by default. Select interactive when the user requests the Blender '
                'window. Switching from headless displays the working model. For a named saved project pass '
                'blend_file; to work in an existing UI scene itself pass use_open_window=true. '
                'If Blender is offline, call get_blender_session_status '
                'and start_blender_session for the intended mode. Verify the live PID, background flag and '
                'filepath before editing. The Windows monitor and its preview update locally from scripts. '
                'Open the interactive 3D viewer with open_blender_workspace or, for a terminal, '
                'open_blender_workspace_in_browser. Leave preview refreshes to the viewer.')
    server = EngineeringServer(SERVER_NAME, instructions=str(prompts['initial_instructions']) + '\n\n' + recovery)
    server.add_tool(control.get_blender_session_status, annotations=ToolAnnotations(readOnlyHint=True))
    server.add_tool(control.start_blender_session, annotations=ToolAnnotations(destructiveHint=False))
    server.add_tool(control.show_blender_monitor, annotations=ToolAnnotations(destructiveHint=False))
    register_workspace(server, control)
    # Match the pinned Blender Lab server's tool discovery (blmcp.main).
    for module in pkgutil.iter_modules(blmcp.tools.__path__):
        if module.name.endswith('_toolcode') or module.name.startswith('_template_'):
            continue
        register = getattr(importlib.import_module(f'blmcp.tools.{module.name}'), 'register', None)
        if register:
            register(server)
    server.run(transport='stdio')


def main():
    uv = shutil.which('uv')
    if not uv:
        raise RuntimeError('Install uv and make it available to this client on PATH')
    base = cache_directory()
    runtime = runtime_directory(base)
    env = os.environ.copy()
    env['BLENDER_ENGINEERING_CACHE'] = str(base.resolve())
    # Use the launcher's desktop Python for the monitor when uv's own
    # interpreter lacks the Tcl/Tk libraries.
    env['BLENDER_ENGINEERING_HOST_PYTHON'] = sys.executable
    # The upstream one-shot CLI helpers use BLENDER_PATH. A bad local setting
    # should surface at tool use and still allow the host to discover recovery.
    try:
        executable = blender_executable(read_settings(base))
    except (ValueError, OSError):
        executable = None
    if executable:
        env.setdefault('BLENDER_PATH', str(executable))
    serve_script = str(Path(__file__).resolve())
    os.chdir(runtime)
    # uv synchronizes the project environment under its own lock across clients.
    env['UV_PROJECT_ENVIRONMENT'] = str(runtime / '.venv')
    args = [uv, 'run', '--project', str(runtime), 'python', serve_script, '--serve']
    if os.name == 'nt':
        # Windows exec spawns a new process and exits the original process.
        # VS Code tracks the original PID, so keep it alive until uv exits.
        return subprocess.call(args, env=env)
    os.execve(uv, args, env)


if __name__ == '__main__':
    try:
        sys.exit(serve() if sys.argv[1:] == ['--serve'] else main())
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        sys.exit(f'Blender Engineering: {error}')
