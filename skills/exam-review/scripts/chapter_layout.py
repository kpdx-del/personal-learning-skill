"""章节 PDF 版式与页幅检查。"""
import re

from PIL import Image
import pypdfium2 as pdfium
from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

WIDTH, HEIGHT = A4
class Page:
    def __init__(self, file, data, kind, images, style):
        self.canvas = Canvas(str(file), pagesize=A4)
        self.canvas.setTitle(file.stem)
        self.canvas.setAuthor('exam-review')
        self.style = style
        self.left = style['margin_pt']
        self.right = WIDTH - self.left
        self.data, self.kind = data, kind
        self.images = {}
        for expr, name in images.items():
            with Image.open(name) as img:
                self.images[expr] = (name, *img.size)

    def text(self, x, y, text, size=12, font='body', color=None):
        self.canvas.setFont(font, size)
        if x + pdfmetrics.stringWidth(text,font,size) > self.right + .1:
            raise ValueError('文字超出右边距，请缩短标题或调整字号：'+text)
        self.canvas.setFillColor(HexColor(color or self.style['ink']))
        self.canvas.drawString(x, HEIGHT-y, text)

    def rule(self, y):
        self.canvas.setStrokeColor(HexColor(self.style['rule']))
        self.canvas.setLineWidth(.45)
        self.canvas.line(self.left, HEIGHT-y, self.right, HEIGHT-y)

    def start(self, title, meta, i, total):
        self.text(self.left, 47, self.data['chapter'], 11, 'bold', self.style['accent'])
        self.text(self.right-pdfmetrics.stringWidth(self.kind,'body',10), 47, self.kind, 10, color=self.style['muted'])
        self.rule(60)
        self.text(self.left, 97, title, self.style['title_pt'], 'bold')
        meta_y = max(122, 97+self.style['title_pt']*.45+14)
        self.text(self.left, meta_y, meta, 10, color=self.style['muted'])
        self.rule(785)
        self.text(self.left, 804, self.data['name'], 9, color=self.style['muted'])
        self.text(self.right-35, 804, f'{i} / {total}', 9, color=self.style['muted'])
        self.y = meta_y + 35

    def heading(self, text):
        self.text(self.left, self.y, text, self.style['heading_pt'], 'bold', self.style['accent'])
        self.y += self.style['heading_pt']+15

    def line(self, text, size=12):
        # 数学保持整体，中文按字、连续拉丁字符按词换行。
        lines, row, used = [], [], 0
        for i, chunk in enumerate(text.split('$')):
            tokens = [chunk] if i % 2 else re.findall(r'[a-zA-Z0-9._-]+|\s+|.', chunk)
            for token in tokens:
                if i % 2:
                    path, w, h = self.images[token]
                    factor = size / (16 * 6)
                    tokenwidth, ht = w*factor+4, h*factor
                    item = (path, tokenwidth, ht)
                else:
                    tokenwidth = pdfmetrics.stringWidth(token, 'body', size)
                    item = (token, tokenwidth, 0)
                if tokenwidth > self.right-self.left:
                    raise ValueError('单个公式或词过宽：' + token)
                if row and used + tokenwidth > self.right-self.left:
                    lines.append(row)
                    row, used = [], 0
                row.append(item)
                used += tokenwidth
        if row:
            lines.append(row)
        for row in lines:
            high = max(size, *(fragment[2] for fragment in row))
            middle = self.y - size*.3 + max(0,high-size)/2
            x = self.left
            for fragment, width, ht in row:
                if ht:
                    self.canvas.drawImage(fragment, x+2, HEIGHT-middle-ht/2, width-4, ht, mask='auto')
                else:
                    self.text(x, middle+size*.3, fragment, size)
                x += width
            self.y += max(size*self.style['line_height'], high+9)
        self.y += 5

    def blocks(self, items):
        for item in items:
            is_eq = item.startswith('$') and item.endswith('$') and item.count('$') == 2
            self.line(item, self.style['formula_pt'] if is_eq else self.style['body_pt'])

    def figure(self, spec, directory):
        file = directory / spec['file']
        with pdfium.PdfDocument(file) as src:
            pg = src[spec['page']-1]
            bmp = pg.render(scale=2.5)
            im = bmp.to_pil()
            crop = im.crop(tuple(round(v*n) for v,n in zip(spec['box'], (im.width,im.height)*2)))
            display = spec['width']
            h = display*crop.height/crop.width
            self.canvas.drawInlineImage(crop, (WIDTH-display)/2, HEIGHT-self.y-h+9, display, h)
            self.y += h+19

    def finish(self):
        if self.y > 771:
            raise ValueError(f'{self.kind} 内容超出页底：{self.y:.0f}')
        self.canvas.showPage()


def write_sheet(sheet, data, total):
    for i, sections in enumerate(data['sheet_pages'], 1):
        sheet.start(data['sheet_title'], data['scope'], i, total)
        for block in sections:
            if data.get('mode') == 'retest':
                sheet.heading(f"{block['id']}   {block['title']}")
                sheet.line('对应第 ' + '、'.join(block['numbers']) + ' 题', 10)
            else:
                sheet.heading(block['title'])
            sheet.blocks(block['body'])
            sheet.y += 9
        sheet.line(data['sheet_source'], 9.5)
        sheet.finish()


def build(data, dest, sources, images, style):
    qs = data['questions']
    mark = lambda q: sum(p['points'] for p in q['answer'])
    points, minutes = sum(map(mark, qs)), sum(q['minutes'] for q in qs)
    def doc(name, kind):
        return Page(dest / (data['name']+name+'.pdf'), data, kind, images, style)
    retest = data.get('mode') == 'retest'
    offset = len(data['sheet_pages']) if retest else 0
    student = doc('习题册', '复测学生卷' if retest else '学生卷')
    if retest:
        write_sheet(student, data, offset + len(qs))
    for i,q in enumerate(qs,1):
        student.start(q['title'], f"第 {i} 题   /   {mark(q)} 分   /   {q['minutes']} 分钟       全册 {points} 分，建议 {minutes} 分钟", offset+i, offset+len(qs))
        if retest:
            student.line('对应知识点   ' + q['topic_label'], 10.5)
        student.blocks(q['stem'])
        if 'figure' in q:
            student.figure(q['figure'], sources)
        student.y += 5
        student.line(q['source'], 9.5)
        student.y += 12
        student.heading('纸笔作答区')
        if 765-student.y < 176:
            raise ValueError('连续手写区少于 62 毫米：'+q['title'])
        y = student.y
        while y < 765:
            student.rule(y)
            y += style['answer_line_pt']
        student.finish()
    student.canvas.save()

    key = doc('解析与评分', '评分参考')
    groups = data['answer_pages']
    if [i for group in groups for i in group] != list(range(1,len(qs)+1)):
        raise ValueError('评分卷题号必须与学生卷一一对应')
    for page_idx,group in enumerate(groups,1):
        key.start('解析与评分', f'全册 {points} 分   /   按步骤给分，等价解法同样适用。分步配分为本册拟定。', page_idx,len(groups))
        for i in group:
            q=qs[i-1]
            key.heading(f"第 {i} 题   {q['title']}   /   {mark(q)} 分")
            if retest:
                key.line(f"学生卷第 {offset+i} 页   /   {q['challenge']}", 10)
            for part in q['answer']:
                key.blocks([f"〔{part['points']} 分〕"+part['text'][0], *part['text'][1:]])
            key.y += 12
        key.finish()
    key.canvas.save()

    if not retest:
        sheet = doc('知识点公式提要', '公式提要')
        write_sheet(sheet, data, len(data['sheet_pages']))
        sheet.canvas.save()


def register_fonts(fonts):
    for name, file in zip(('body', 'bold'), fonts):
        pdfmetrics.registerFont(TTFont(name, str(file), subfontIndex=0))


def check_size(file):
    pages = PdfReader(file).pages
    if any(abs(float(p.mediabox.width)-WIDTH) > .1 or abs(float(p.mediabox.height)-HEIGHT) > .1 for p in pages):
        raise ValueError('纸张不符合 A4：'+file.name)
