"""从一份章节 JSON 生成学生卷、评分卷与公式提要。使用方法见 references/chapter-packs.md。"""
import argparse
import ast
import hashlib
import json
import operator
from chapter_theme import load_theme
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.Pow: operator.pow}
FIELD = re.compile(r'\[\[(\w+)(?::([.\d]+[fg]))?\]\]')


def number(node, values):
    if isinstance(node, ast.Name):
        return values[node.id]
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -number(node.operand, values)
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        return OPS[type(node.op)](number(node.left, values), number(node.right, values))
    raise ValueError('计算式只支持数值、已定义的变量和算术运算')


def resolve(item):
    values = dict(item.get('values', {}))
    for key, expr in item.get('computed', {}).items():
        values[key] = number(ast.parse(expr, mode='eval').body, values)

    def sub(obj):
        if isinstance(obj, str):
            return FIELD.sub(lambda m: format(values[m[1]], m[2] or 'g'), obj)
        if isinstance(obj, list):
            return [sub(v) for v in obj]
        if isinstance(obj, dict):
            return {k: sub(v) for k, v in obj.items()}
        return obj
    return sub(item)


def prepare_retest(data):
    """核对双向索引。是否符合考纲、是否比上次更难仍需逐题核实。"""
    if not data.get('questions') or not data.get('sheet_pages') or not all(data['sheet_pages']):
        raise ValueError('复测必须有知识点和题目，每页至少列一个知识点')
    topics = {}
    for page in data['sheet_pages']:
        for block in page:
            code = block.get('id')
            title = block.get('title')
            if not isinstance(code, str) or not re.fullmatch(r'K[1-9]\d*', code) or code in topics:
                raise ValueError('知识点编号应为不重复的 K1、K2 等')
            if not isinstance(title, str) or not title.strip() or '$' in title or not block.get('body'):
                raise ValueError(f'{code} 需要纯文字标题与复习要点')
            topics[code] = block
            block['numbers'] = []
    for i, q in enumerate(data['questions'], 1):
        codes = q.get('topics')
        if (not isinstance(codes, list) or not codes
                or any(not isinstance(c, str) or c not in topics for c in codes)
                or len(set(codes)) != len(codes)):
            raise ValueError(f'第 {i} 题需标明有效且不重复的知识点编号')
        for field in ('challenge', 'source'):
            if not isinstance(q.get(field), str) or not q[field].strip():
                raise ValueError(f'第 {i} 题缺少 {field}，须注明难度变化和考纲依据')
        q['topic_label'] = '  ·  '.join(f"{c} {topics[c]['title']}" for c in codes)
        for c in codes:
            topics[c]['numbers'].append(str(i))
    for code, block in topics.items():
        if not block['numbers']:
            raise ValueError(f'{code} 没有对应复测题')


def formulas(obj):
    if isinstance(obj, dict):
        for value in obj.values():
            yield from formulas(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from formulas(value)
    elif isinstance(obj, str):
        if obj.count('$') % 2:
            raise ValueError('数学分隔符不成对：' + obj)
        yield from re.findall(r'\$([^$]+)\$', obj)


def math_images(data, work, executable, style):
    expressions = sorted(set(formulas(data)))
    files = {s: str(work / (hashlib.sha256(s.encode()).hexdigest()+'.png')) for s in expressions}
    manifest = work / 'math.json'
    manifest.write_text(json.dumps({'files': files, 'fontset': style['math_fontset'], 'ink': style['ink']}), encoding='utf8')
    # 与 paper_pdf.py 一样使用 MathText；独立进程支持本机 PDF 与数学依赖分属两个环境。
    subprocess.run([executable, str(Path(__file__).with_name('chapter_math.py')), str(manifest)], check=True)
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('content', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--math-python', default=sys.executable)
    parser.add_argument('--theme', type=Path, help='覆盖默认颜色、字体与排版的 JSON 文件')
    parser.add_argument('--preview', type=Path, help='保存逐页 PNG 供检查')
    parser.add_argument('--reuse', action='store_true', help='在同一运行环境校验并复用已有文件')
    args = parser.parse_args()
    started = time.perf_counter()
    data = json.loads(args.content.read_text(encoding='utf-8-sig'))
    if not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+', data['name']) or data['name'] in ('.','..'):
        raise ValueError('name 应为文件名，不能包含目录或路径分隔符')
    if data.get('mode') == 'retest':
        prepare_retest(data)
    style, fonts = load_theme(args.theme)
    receipt = None
    if args.reuse:
        from chapter_cache import Receipt, digest
        receipt = Receipt(args, data, fonts)
        if receipt.matches():
            print(f'{data["name"]}  已核验并复用现有成品；模板 {style["name"]}；本地用时 {time.perf_counter()-started:.2f} 秒')
            return
    data['questions'] = [resolve(q) for q in data['questions']]
    args.out.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=args.out)))
        with ThreadPoolExecutor(max_workers=1) as pool:
            math = pool.submit(math_images, data, work, args.math_python, style)
            from chapter_layout import build, check_size, register_fonts
            register_fonts(fonts)
            images = math.result()
        build(data, work, args.content.resolve().parent, images, style)
        products = sorted(work.glob('*.pdf'))
        for pdf in products:
            check_size(pdf)
        outputs = [(p, args.out/p.name) for p in products]
        if args.preview:
            args.preview.mkdir(parents=True, exist_ok=True)
            preview_dir = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=args.preview)))
            with ThreadPoolExecutor(max_workers=len(products)) as pool:
                jobs = [pool.submit(render_preview, pdf, preview_dir) for pdf in products]
                for job in jobs:
                    job.result()
            outputs.extend((p, args.preview/p.name) for p in sorted(preview_dir.glob('*.png')))
        if receipt:
            staged_hashes = {src.name: digest(src) for src,_ in outputs}
        for src, target in outputs:
            os.replace(src, target)
        if receipt:
            receipt.save(staged_hashes)
    print(f'{data["name"]}  {len(data["questions"])} 题，{len(products)} 份 PDF；模板 {style["name"]}；本地用时 {time.perf_counter()-started:.2f} 秒')


def render_preview(pdf, directory):
    subprocess.run(['pdftoppm', '-scale-to', '1080', '-png', str(pdf), str(directory/pdf.stem)], check=True)


if __name__ == '__main__':
    main()
