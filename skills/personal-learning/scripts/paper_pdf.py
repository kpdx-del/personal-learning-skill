"""单题分页 A4 纸卷。正文、公式和图像均在实际占用尺寸上分页。"""
import io
import re
import unicodedata
from pathlib import Path

import pymupdf as pdf
from matplotlib.mathtext import math_to_image
from matplotlib.font_manager import FontProperties
from matplotlib import get_data_path
from itertools import groupby
from PIL import Image, ImageOps

from question_bank import ANSWER_MARKER, digest, read_json

MM = 72 / 25.4


class Layout:
    def __init__(self, config, title, meta, identity):
        self.doc = pdf.open()
        self.title, self.meta, self.identity = title, meta, identity
        self.fontfile = config["font"]
        self.font = pdf.Font(fontfile=self.fontfile) if self.fontfile else pdf.Font("cjk")
        self.altfile = str(Path(get_data_path())/"fonts"/"ttf"/"DejaVuSans.ttf")
        self.alt = pdf.Font(fontfile=self.altfile)
        self.margin = config["margin_mm"] * MM
        self.size = config["body_pt"]
        self.width, self.height = pdf.paper_size("a4")
        self.right, self.bottom = self.width-self.margin, self.height-58

    def runs(self,value):
        for primary, chars in groupby(value,lambda c: bool(self.font.has_glyph(ord(c)))):
            run="".join(chars)
            if not primary and any(not self.alt.has_glyph(ord(c)) for c in run):
                raise ValueError(f"印刷字体缺少字形：{run}")
            yield (self.font,"Study",self.fontfile,run) if primary else (self.alt,"StudyAlt",self.altfile,run)

    def measure(self,value,size):
        return sum(font.text_length(run,fontsize=size) for font,_,_,run in self.runs(value))

    def label(self, x, y, value, size):
        for font,name,file,run in self.runs(value):
            self.page.insert_text((x,y),run,fontname=name,fontfile=file,fontsize=size)
            x+=font.text_length(run,fontsize=size)

    def new_page(self, heading):
        self.heading = heading
        self.page = self.doc.new_page(width=self.width,height=self.height)
        if not self.fontfile:
            self.page.insert_font(fontname="Study", fontbuffer=self.font.buffer)
        self.label(self.margin,52,self.title,21)
        self.label(self.margin,76,self.meta,10)
        self.page.draw_line((self.margin,89),(self.right,89),width=1)
        self.label(self.margin,112,heading,13)
        self.y = 140

    def reserve(self, height):
        if self.y+height > self.bottom:
            self.new_page(self.heading.split(" · 续")[0]+" · 续")
        if self.y+height > self.bottom:
            raise ValueError("单个排版块超出一页，请拆分公式或图像")

    def paragraph(self, value, size=None):
        size = size or self.size
        for line in value.splitlines():
            if line.startswith("$$") or line.endswith("$$"):
                if not (line.startswith("$$") and line.endswith("$$") and len(line)>4):
                    raise ValueError("公式须单独一行，用双美元符号包围")
                self.formula(line[2:-2].strip())
                continue
            if "$$" in line:
                raise ValueError("独立公式应另起一行")
            if not line.strip():
                self.y+=7
                continue
            # 保留中英文混排的字宽以及源码缩进。
            pieces = re.findall(r"[A-Za-z0-9_]+|.",line)
            current=""
            for piece in pieces:
                if self.measure(current+piece,size)>self.right-self.margin:
                    if not current or self.measure(piece,size)>self.right-self.margin:
                        raise ValueError("单词过长，请在可读位置换行")
                    self.reserve(size*1.55)
                    self.label(self.margin,self.y,current,size)
                    self.y+=size*1.55
                    current=""
                current+=piece
            self.reserve(size*1.55)
            self.label(self.margin,self.y,current,size)
            self.y+=size*1.55
        self.y+=5

    def formula(self, expression):
        buf=io.BytesIO()
        math_to_image("$"+expression+"$",buf,prop=FontProperties(size=15),format="pdf")
        with pdf.open(stream=buf.getvalue(),filetype="pdf") as math:
            bounds=math[0].rect
            scale=min(1,(self.right-self.margin)/bounds.width)
            if scale<0.82:
                raise ValueError("公式过宽，请分行")
            h=bounds.height*scale
            self.reserve(h+12)
            rect=pdf.Rect(self.margin,self.y-6,self.margin+bounds.width*scale,self.y+h-6)
            self.page.show_pdf_page(rect,math,0)
            self.y+=h+10

    def figure(self,q,min_dpi):
        if not q.get("figure"):
            return
        path=Path(q["figure"])
        if digest(path)!=q["figure_sha256"]:
            raise ValueError("配图已更改，请重新核对")
        width=q.get("width_mm",115)*MM
        if not 45*MM<=width<=self.right-self.margin:
            raise ValueError("配图印刷宽度超出范围")
        with Image.open(path) as original:
            im=ImageOps.exif_transpose(original).convert("RGBA")
            bg=Image.new("RGBA",im.size,"white")
            bg.alpha_composite(im)
            gray=bg.convert("L")
            if gray.width/width*72<min_dpi or gray.getextrema()[1]-gray.getextrema()[0]<32:
                raise ValueError("配图有效分辨率或黑白对比度不足")
            height=width*gray.height/gray.width
            self.reserve(height+35)
            buf=io.BytesIO()
            gray.save(buf,format="PNG")
            self.page.insert_image(pdf.Rect(self.margin,self.y,self.margin+width,self.y+height),stream=buf.getvalue())
        self.y+=height+17
        self.paragraph(q["caption"],10)

    def write_space(self,minimum):
        self.reserve(minimum*MM)
        self.label(self.margin,self.y,"手写作答区",10)
        y=self.y+22
        while y<self.bottom:
            self.page.draw_line((self.margin,y),(self.right,y),color=(.83,.83,.83),width=.35)
            y+=27

    def save(self,path):
        for n,p in enumerate(self.doc,1):
            self.page=p
            self.label(self.margin,self.height-29,f"{self.identity}     {n} / {len(self.doc)}",9)
        self.doc.subset_fonts()
        self.doc.save(path,garbage=4,deflate=True)
        self.doc.close()


def generate(root, subject, mode, minutes, paper_id, qs, student, key):
    cfg=read_json(root/"templates"/"纸卷版式.json")
    if cfg["font"]:
        cfg["font"] = str(root / cfg["font"])
    meta=f"{subject}   /   {mode}     {minutes} 分钟     共 {len(qs)} 题     满分 {sum(q['points'] for q in qs)} 分"
    for solutions, path in ((False,student),(True,key)):
        layout=Layout(cfg,"答案与评分标准" if solutions else "学生作答卷",meta,paper_id)
        try:
            for n,q in enumerate(qs,1):
                code=f"Q{q['id']:04}"
                layout.new_page(f"第 {n} 题   {code}   /   {q['points']} 分")
                src=q["sources"][0]
                credits = [src['origin'], src.get('school'), src['author'], src.get('year')]
                layout.paragraph("  ·  ".join(str(value) for value in credits if value) + "\n"
                                 + f"{src['course']}  ·  {src['number']}", 10)
                if solutions:
                    layout.paragraph("解题过程",13)
                    layout.paragraph(q["solution"])
                    layout.paragraph("评分标准",13)
                    for step in q["rubric"]:
                        layout.paragraph(f"{step['points']} 分   {step['criterion']}")
                    layout.paragraph("来源与使用条件",13)
                    for src in q["sources"]:
                        layout.paragraph(f"{src.get('school','')} {src['title']}  {src.get('year','')}  {src['number']}\n"
                                         +src["rights"]+"\n"+src["link"]+
                                         ("\n"+src["license_url"] if src.get("license_url") else "")+
                                         ("\n参考解答  "+src["answer_link"] if src.get("answer_link") else "")+
                                         ("\n改编说明  "+src["changes"] if src.get("changes") else ""),9)
                else:
                    layout.paragraph(q["stem"])
                    layout.figure(q,cfg["minimum_image_dpi"])
                    if src.get("license_url"):
                        layout.paragraph(src["rights"].split("；")[0]+"  ·  "+src["link"],9)
                    layout.write_space(cfg["writing_mm"])
            layout.save(path)
        finally:
            if not layout.doc.is_closed:
                layout.doc.close()
    check_pair(student,key,qs)


def check_pair(student,key,qs):
    for path,answer in ((student,False),(key,True)):
        with pdf.open(path) as doc:
            contents=[]
            groups={}
            for page in doc:
                if abs(page.rect.width-595)>1 or abs(page.rect.height-842)>1:
                    raise ValueError("页面不是 A4")
                text=page.get_text()
                title="答案与评分标准" if answer else "学生作答卷"
                if title not in text.splitlines()[:2]:
                    raise ValueError("试卷角色或页首错误")
                if "\ufffd" in text:
                    raise ValueError("检测到缺字替换符")
                pix=page.get_pixmap(matrix=pdf.Matrix(.5,.5),colorspace=pdf.csGRAY)
                if min(pix.samples)>100:
                    raise ValueError("检测到空白页面")
                for b in page.get_text("blocks"):
                    if not (page.rect+(-1,-1,1,1)).contains(pdf.Rect(b[:4])):
                        raise ValueError("文字超出版面")
                contents.append(text)
                header=re.search(r"第\s*\d+\s*题\s*(Q\d+)\s*/",text)
                if not header:
                    raise ValueError("缺少题目标识")
                groups.setdefault(header[1],[]).append(page.number)
            all_text="\n".join(contents)
            codes=[f"Q{q['id']:04}" for q in qs]
            markers=[]
            for page_text in contents:
                header=re.search(r"第\s*(\d+)\s*题\s*(Q\d+)\s*/\s*(\d+)\s*分",page_text)
                if not header:
                    raise ValueError("页首缺少题号")
                marker=(int(header[1]),header[2],int(header[3]))
                if not markers or markers[-1]!=marker:
                    markers.append(marker)
            if markers!=[(n,code,q["points"]) for n,(code,q) in enumerate(zip(codes,qs),1)]:
                raise ValueError("题序、题号或分值不匹配")
            if not answer and ("答案与评分标准" in all_text or "解题过程\n" in all_text or ANSWER_MARKER.search(all_text)):
                raise ValueError("学生卷出现答案栏")
            for q,code in zip(qs,codes):
                pages=[doc[idx] for idx in groups[code]]
                def compact(s):
                    return "".join(unicodedata.normalize("NFKC",s).split())
                body=compact("".join(p.get_text(clip=pdf.Rect(0,120,p.rect.width,p.rect.height-42)) for p in pages))
                expected=[q["solution"],"评分标准",*(s["criterion"] for s in q["rubric"])] if answer else [q["stem"],"手写作答区"]
                if not answer and q.get("figure"):
                    expected.append(q["caption"])
                    if not any(p.get_image_info() for p in pages):
                        raise ValueError(f"{code} 缺少题图")
                formulas=0
                for block in expected:
                    for line in block.splitlines():
                        if line.startswith("$$") and line.endswith("$$"):
                            formulas+=1
                        elif compact(line) not in body:
                            raise ValueError(f"{code} 排印缺少内容：{line[:30]}")
                drawn=sum(sum(x[2]==0 for x in p.get_xobjects()) for p in pages)
                if drawn!=formulas:
                    raise ValueError(f"{code} 公式图元数量与原文不一致")
