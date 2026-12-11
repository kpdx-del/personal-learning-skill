"""将章节中去重的 LaTeX 表达式写为 432 dpi 公式图。"""
import json
import sys
from pathlib import Path
from matplotlib import rcParams
from matplotlib.font_manager import FontProperties
from matplotlib.mathtext import math_to_image

if __name__ == '__main__':
    job = json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))
    rcParams['mathtext.fontset'] = job['fontset']
    for expression, path in job['files'].items():
        math_to_image('$'+expression+'$', path, prop=FontProperties(size=16),
                      dpi=432, format='png', color=job['ink'])
