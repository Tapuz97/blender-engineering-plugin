"""Check the shared local launcher and plugin metadata without starting Blender."""
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build_plugin import build
from build_claude_desktop import build as build_standalone
from launch_blender_mcp import SERVER_NAME, BUNDLE, ROOT


def read(file):
    return json.loads(Path(file).read_text(encoding='utf8'))


plugin = read('plugin.json')
codex = read('.codex-plugin/plugin.json')
claude = read('.claude-plugin/plugin.json')
cursor = read('.cursor-plugin/plugin.json')
gemini = read('gemini-extension.json')
for manifest in (codex, claude, cursor, gemini, read('.claude-plugin/marketplace.json')['plugins'][0]):
    assert manifest['name'] == plugin['name'] == 'blender-engineering'
    assert manifest['version'] == plugin['version'] == read('app/package.json')['version']

ui = plugin['extensions']['com.openai']
assert ui['requires_local_executor'] is True
assert ui['interface'] == codex['interface']
for field in ('logo','composerIcon'):
    assert Path(codex['interface'][field]).is_file()
assert Path(cursor['logo']).is_file()
assert codex['mcpServers'] == cursor['mcpServers'] == './.mcp.json'
assert codex['skills'] == './skills/'
skills = list(Path('skills').glob('*/SKILL.md'))
assert {skill.parent.name for skill in skills} == {
    'blender-engineering', 'blender-setup', 'blender-assembly-fit',
    'blender-print-verification', 'blender-addons',
}
for skill in skills:
    assert 'name: '+skill.parent.name in skill.read_text(encoding='utf8').split('---',2)[1]
    for target in re.findall(r'\]\(([^)]+)\)', skill.read_text(encoding='utf8')):
        if target.startswith(('./', '../')):
            assert (skill.parent / target.partition('#')[0]).is_file(), (skill, target)

assert SERVER_NAME == 'blender-10x-mcp'
for manifest, root in [(read('mcp.json'), 'PLUGIN_ROOT'),
                       (read('.mcp.json'), 'CLAUDE_PLUGIN_ROOT'),
                       (gemini, 'extensionPath')]:
    assert set(manifest['mcpServers']) == {SERVER_NAME}
    server = manifest['mcpServers'][SERVER_NAME]
    assert server.get('type', 'stdio') == 'stdio'
    assert server['command'] == 'python'
    assert server['args'] == ['${'+root+'}/scripts/launch_blender_mcp.py']
    path = server['args'][0].replace('${'+root+'}', str(Path.cwd()))
    assert Path(path).is_file()
print('Checked portable, Codex, Claude Code, Cursor and Gemini CLI manifests')

with TemporaryDirectory() as temp:
    with ZipFile(build(Path(temp))) as combined, ZipFile(build_standalone(Path(temp))) as solo:
        for package in (combined, solo):
            assert package.testzip() is None
            assert {'scripts/launch_blender_mcp.py', 'app/dist/index.html', 'scripts/session_monitor.py',
                    'vendor/webview2/x64/WebView2Loader.dll', BUNDLE.relative_to(ROOT).as_posix()} <= set(package.namelist())
            assert not any(name.startswith(('.git', 'app/src/', 'tests/', 'app/node_modules/'))
                           or name.endswith('marketplace.json') for name in package.namelist())
        assert json.loads(solo.read('manifest.json'))['name'] == SERVER_NAME
        assert not any(name.startswith('skills/') for name in solo.namelist())
        assert {'plugin.json', 'mcp.json', '.mcp.json', '.codex-plugin/plugin.json',
                '.claude-plugin/plugin.json'} <= set(combined.namelist())
        assert all(skill.as_posix() in combined.namelist() for skill in skills)
        for name in set(solo.namelist()) - {'manifest.json'}:
            assert combined.read(name) == solo.read(name), name
print('Verified one plugin with five skills and the same standalone MCP runtime')
