"""Check the shared local launcher and plugin metadata without starting Blender."""
import json
from pathlib import Path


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
assert len(skills) >= 5
for skill in skills:
    assert 'name: '+skill.parent.name in skill.read_text(encoding='utf8').split('---',2)[1]

for manifest, root in [(read('mcp.json'), 'PLUGIN_ROOT'),
                       (read('.mcp.json'), 'CLAUDE_PLUGIN_ROOT'),
                       (gemini, 'extensionPath')]:
    assert set(manifest['mcpServers']) == {'blender_lab'}
    server = manifest['mcpServers']['blender_lab']
    assert server.get('type', 'stdio') == 'stdio'
    assert server['command'] == 'python'
    assert server['args'] == ['${'+root+'}/scripts/launch_blender_mcp.py']
    path = server['args'][0].replace('${'+root+'}', str(Path.cwd()))
    assert Path(path).is_file()
print('Checked portable, Codex, Claude Code, Cursor and Gemini CLI manifests')
