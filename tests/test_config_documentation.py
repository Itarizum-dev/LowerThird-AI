"""Keep documented defaults and the setup template aligned with config.py."""
import ast
import re
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def config_defaults():
    defaults = {}
    tree = ast.parse((ROOT / 'facilitator/config.py').read_text())
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.targets[0], ast.Name):
            continue
        name = node.targets[0].id
        for call in ast.walk(node.value):
            if not isinstance(call, ast.Call):
                continue
            is_getenv = isinstance(call.func, ast.Attribute) and call.func.attr == 'getenv'
            is_setting = isinstance(call.func, ast.Name) and call.func.id == '_setting'
            if ((is_getenv and len(call.args) >= 2) or (is_setting and len(call.args) >= 3)) and isinstance(call.args[0], ast.Constant):
                defaults[name] = ast.literal_eval(call.args[-1])
                break
    return defaults


def test_configuration_documents_all_configuration_defaults():
    rows = dict(re.findall(r'^\| `([A-Z_]+)` \| `([^`]*)` \|',
                           (ROOT / 'docs/configuration.md').read_text(), re.MULTILINE))
    for name, default in config_defaults().items():
        assert name in rows, f'Missing documented setting: {name}'
        assert rows[name] == default, f'Incorrect documented default: {name}'
    assert rows['STT_START_LOCAL'] == 'true'
    assert rows['VOICEVOX_START_LOCAL'] == 'true'


def test_setup_template_matches_code_defaults():
    values = dotenv_values(ROOT / '.env.example')
    for name, default in config_defaults().items():
        assert name in values, f'Missing template setting: {name}'
        assert (values[name] or '') == default, f'Incorrect template default: {name}'


def test_readme_uses_current_overlay_controls():
    readme = (ROOT / 'README.md').read_text()
    for label in ('議事録', '一時停止', 'コメントを隠す', 'まとめ', '会話', '押して話す'):
        assert label in readme
    assert 'キャラクターをクリック' not in readme
    assert 'benchmark_vad' not in readme  # module is absent from this repository


def test_empty_inline_values_do_not_turn_comments_into_credentials():
    values = dotenv_values(ROOT / '.env.example')
    for name in ('VOICEVOX_CA_CERT', 'STT_CA_CERT', 'STT_BASIC_AUTH'):
        assert values[name] == ''
    for line in (ROOT / '.env.example').read_text().splitlines():
        assert not re.match(r'^[A-Z_]+=\s+#', line), line.split('=')[0]


def test_readme_links_configuration_and_packaged_launch():
    readme = (ROOT / 'README.md').read_text()
    assert '(docs/configuration.md)' in readme
    for command in ('lowerthird-ai --init', 'lowerthird-ai --demo', './start.sh'):
        assert command in readme
    operations = (ROOT / 'docs/operations.md').read_text()
    assert '~/Library/Application Support/LowerThird-AI/data/' in operations
    assert 'VOICEVOX_START_LOCAL' in operations
