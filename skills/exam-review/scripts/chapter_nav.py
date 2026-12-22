"""为多章解析册绘制 PDF 内部跳转格。坐标以 ReportLab 原点为准，单位 pt。"""
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth


# 每个格子的文字都应自带章号、资料类型或动作，黑白打印时仍可辨识。
COLORS = {
    "nav": ("#EDF2F5", "#22394B"),
    "current": ("#153D50", "#FFFFFF"),
    "ppt": ("#E1F4EC", "#095941"),
    "supplement": ("#FFF0DA", "#803C09"),
    "back": ("#E9EFFD", "#203F78"),
}


def draw_tiles(canvas, items, *, left, right, top, bottom, font="body", size=10):
    """绘制 (文字, 书签名, 样式) 序列，返回下一块内容的上边界。"""
    gap = 4
    height = size + 10
    if not (0 <= left < right and 0 <= bottom < top and size > 0):
        raise ValueError("请检查导航区域和字号")
    x, y = left, top
    boxes = []
    for label, target, kind in items:
        if not label.strip() or not target.strip() or kind not in COLORS:
            raise ValueError(f"请核对格子文字、书签和样式 {label!r} {target!r} {kind!r}")
        width = max(36, stringWidth(label, font, size) + 16)
        if width > right - left:
            raise ValueError(f"请缩短格子文字 {label}")
        if x + width > right:
            x, y = left, y - height - gap
        if y - height < bottom:
            raise ValueError(f"导航区不足，请增加留白或分页 {label}")
        boxes.append((label, target, kind, x, y, width))
        x += width + gap

    if not boxes:
        return top
    canvas.saveState()
    try:
        canvas.setFont(font, size)
        for label, target, kind, x, y, width in boxes:
            fill, ink = COLORS[kind]
            canvas.setFillColor(HexColor(fill))
            canvas.rect(x, y - height, width, height, stroke=0, fill=1)
            canvas.setFillColor(HexColor(ink))
            canvas.drawCentredString(x + width / 2, y - height / 2 - size * .34, label)
            canvas.linkRect("", target, (x, y - height, x + width, y), relative=0, thickness=0)
    finally:
        canvas.restoreState()
    return y - height - gap


def top_bar(canvas, chapters, current=None, **layout):
    """chapters 按目录顺序提供 (章名, 书签名)，current 为当前章的书签名。"""
    tabs = [("目录", "contents", "nav")]
    seen = {"contents", "lookup"}
    for label, target in chapters:
        if target in seen:
            raise ValueError(f"章书签重复或与目录、查题冲突 {target}")
        seen.add(target)
        tabs.append((label, target, "current" if current == target else "nav"))
    if current is not None and current not in seen - {"contents", "lookup"}:
        raise ValueError(f"找不到当前章 {current}")
    tabs.append(("查题", "lookup", "nav"))
    return draw_tiles(canvas, tabs, **layout)
