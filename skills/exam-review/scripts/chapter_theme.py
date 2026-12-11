"""Load the installed default paper theme and optional user overrides."""
import json
import math
import os
import re
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / 'assets' / 'default-theme.json'


def load_theme(override):
    defaults = json.loads(DEFAULT.read_text(encoding='utf-8-sig'))
    changes = json.loads(override.read_text(encoding='utf-8-sig')) if override else {}
    if not isinstance(changes, dict) or changes.keys() - defaults.keys():
        raise ValueError('模板必须是 JSON 对象，字段名见 default-theme.json')
    style = defaults | changes
    for key in ('ink', 'accent', 'muted', 'rule'):
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', style[key]):
            raise ValueError(f'{key} 需要六位十六进制颜色，例如 #176568')
    for key in ('title_pt', 'heading_pt', 'body_pt', 'formula_pt', 'margin_pt', 'line_height', 'answer_line_pt'):
        value = style[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f'{key} 需要有限正数')
    if style['margin_pt'] >= 595.27 / 2:
        raise ValueError('页边距未留下正文宽度')
    fonts = []
    for key in ('body_font', 'heading_font'):
        configured = Path(style[key])
        font = configured if configured.is_absolute() else ((override if key in changes else DEFAULT).parent / configured)
        if not font.is_file() and configured.name == str(configured) and os.environ.get('WINDIR'):
            font = Path(os.environ['WINDIR']) / 'Fonts' / configured
        if not font.is_file():
            raise FileNotFoundError(f'{key} 找不到字体 {configured}；可指定字体文件路径')
        fonts.append(font.resolve())
    return style, fonts
