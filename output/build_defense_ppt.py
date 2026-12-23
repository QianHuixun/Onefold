from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.oxml.ns import qn
from lxml import etree
import os

# ---------------------------------------------------------------- palette
BG      = RGBColor(0x08, 0x08, 0x0A)
TEXT    = RGBColor(0xF2, 0xEA, 0xDD)
MUTED   = RGBColor(0xA7, 0xA1, 0x96)
DIM     = RGBColor(0x7F, 0x7A, 0x71)
GOLD    = RGBColor(0xD4, 0xAF, 0x70)
BLUE    = RGBColor(0x86, 0xAD, 0xB9)
CORAL   = RGBColor(0xD6, 0x86, 0x70)
PANEL   = RGBColor(0x0D, 0x0F, 0x12)
PANEL2  = RGBColor(0x11, 0x14, 0x18)
LINE    = RGBColor(0x27, 0x2A, 0x30)
WHITE   = RGBColor(0xFF, 0xFF, 0xFF)

DISPLAY = "Songti SC"
BODY    = "Hiragino Sans GB"
LATIN   = "Helvetica Neue"
SERIF   = "Baskerville"

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
prs.core_properties.title = "Onefold · 归一｜项目答辩"
prs.core_properties.author = "郭宇杰"
prs.core_properties.subject = "AI 资讯聚合中的多源事件合并与摘要方法研究及系统实现"
prs.core_properties.keywords = "Onefold, 归一, AI资讯聚合, 事件合并, 摘要, 答辩"

ASSET = "ppt_assets"


def set_run_font(run, name, size=None, color=None, bold=None, italic=None):
    run.font.name = name
    if size is not None:
        run.font.size = Pt(size)
    if color is not None:
        run.font.color.rgb = color
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    # make CJK glyphs use the same face
    rPr = run._r.get_or_add_rPr()
    latin = rPr.get_or_add_latin()
    latin.set("typeface", name)
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = etree.SubElement(rPr, qn("a:ea"))
        latin.addnext(ea)
    ea.set("typeface", name)
    cs = rPr.find(qn("a:cs"))
    if cs is None:
        cs = etree.SubElement(rPr, qn("a:cs"))
        ea.addnext(cs)
    cs.set("typeface", name)


def add_text(slide, x, y, w, h, text, font=BODY, size=14, color=TEXT, bold=False,
             italic=False, align=PP_ALIGN.LEFT, valign=MSO_ANCHOR.TOP,
             line_spacing=1.0, space_after=0, margins=(0, 0, 0, 0)):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left, tf.margin_right, tf.margin_top, tf.margin_bottom = [Inches(m) for m in margins]
    tf.vertical_anchor = valign
    lines = str(text).split("\n")
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        p.space_before = Pt(0)
        p.space_after = Pt(space_after)
        r = p.add_run()
        r.text = line
        set_run_font(r, font, size, color, bold, italic)
    return box


def add_rich(slide, x, y, w, h, paragraphs, font=BODY, size=14, color=TEXT,
             align=PP_ALIGN.LEFT, valign=MSO_ANCHOR.TOP, line_spacing=1.0):
    """paragraphs: list of list of (text, dict(overrides))"""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = valign
    for i, runs in enumerate(paragraphs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        p.space_before = Pt(0)
        p.space_after = Pt(0)
        for text, opts in runs:
            r = p.add_run()
            r.text = text
            set_run_font(
                r,
                opts.get("font", font),
                opts.get("size", size),
                opts.get("color", color),
                opts.get("bold", False),
                opts.get("italic", False),
            )
    return box


def add_rect(slide, x, y, w, h, fill=None, line=None, lw=0.75, rounded=False, radius=0.04, dash=None):
    shp = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE,
        Inches(x), Inches(y), Inches(w), Inches(h)
    )
    if rounded:
        try:
            shp.adjustments[0] = radius
        except Exception:
            pass
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(lw)
        if dash is not None:
            shp.line.dash_style = dash
    shp.shadow.inherit = False
    return shp


def add_line(slide, x1, y1, x2, y2, color=LINE, width=0.6):
    conn = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    conn.line.color.rgb = color
    conn.line.width = Pt(width)
    return conn


def add_bg(slide, cover=False):
    img = os.path.join(ASSET, "cover_bg.jpg" if cover else "bg.jpg")
    slide.shapes.add_picture(img, 0, 0, width=prs.slide_width, height=prs.slide_height)


def add_header(slide, section, title=None, dek=None, page=None, cover=False):
    # brand
    add_text(slide, 0.72, 0.27, 4.0, 0.22, "ONEFOLD  /  归一", font=LATIN, size=8.5, color=DIM)
    if section:
        add_text(slide, 8.5, 0.27, 4.1, 0.22, section, font=BODY, size=8.5, color=GOLD, align=PP_ALIGN.RIGHT)
    if title is not None:
        add_text(slide, 0.72, 0.72, 11.9, 0.82, title, font=DISPLAY, size=30, color=TEXT)
    if dek is not None:
        add_text(slide, 0.72, 1.46, 11.8, 0.42, dek, font=BODY, size=13, color=MUTED)
    # rule
    add_line(slide, 0.72, 0.59, 12.61, 0.59, color=LINE, width=0.5)
    # footer
    add_line(slide, 0.72, 7.06, 12.61, 7.06, color=LINE, width=0.5)
    add_text(slide, 0.72, 7.12, 4.5, 0.18, "Onefold  ·  项目答辩", font=BODY, size=7.5, color=DIM)
    if page is not None:
        add_text(slide, 11.9, 7.12, 0.72, 0.18, page, font=LATIN, size=7.5, color=DIM, align=PP_ALIGN.RIGHT)


def add_notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


def new_slide(cover=False):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_bg(s, cover=cover)
    return s

# --------------------------------------------------------------------- 01 cover
s = new_slide(cover=True)
add_text(s, 0.72, 0.62, 5.0, 0.22, "PROJECT DEFENSE   /   2026", font=LATIN, size=9, color=GOLD)
add_text(s, 0.72, 1.44, 5.4, 1.36, "Onefold", font=SERIF, size=92, color=TEXT)
add_text(s, 5.75, 1.73, 1.8, 0.72, "归一", font=DISPLAY, size=42, color=GOLD)
add_text(s, 0.75, 2.92, 7.5, 0.58, "AI 资讯聚合中的多源事件合并与摘要方法研究及系统实现",
         font=DISPLAY, size=19, color=TEXT)
add_text(s, 0.75, 3.55, 5.4, 0.35, "多源报道，一个事件。", font=BODY, size=15, color=GOLD)
add_text(s, 0.75, 3.95, 5.8, 0.28, "Manifold reports, onefold story.", font=SERIF, size=12.5, color=MUTED, italic=True)
# short rule
add_line(s, 0.75, 5.18, 3.75, 5.18, color=GOLD, width=1.0)
add_text(s, 0.75, 5.36, 5.9, 0.26, "答辩人  郭宇杰", font=BODY, size=12.5, color=TEXT)
add_text(s, 0.75, 5.69, 5.9, 0.26, "学号  233020992", font=BODY, size=12.5, color=MUTED)
add_text(s, 0.75, 6.02, 6.2, 0.26, "成都锦城学院 · 计算机与软件学院", font=BODY, size=12.5, color=MUTED)
add_text(s, 0.75, 6.62, 3.4, 0.22, "2026.12", font=LATIN, size=9.5, color=DIM)
add_notes(s, "【约 20 秒】各位老师好，我是郭宇杰。我的项目是 Onefold 归一，一个把多源 AI 资讯合并成事件的阅读系统。今天用五分钟汇报它解决什么问题、怎么做、做到什么程度。")

# --------------------------------------------------------------------- 02 problem
s = new_slide()
add_header(s, "01  /  问题", "资讯已经足够多，缺的是把报道汇成事件的那一层", page="02")
add_text(s, 0.72, 1.92, 6.0, 0.3, "同一事件，三种写法    /    示意", font=BODY, size=9, color=GOLD)
# timeline
add_line(s, 1.1, 2.43, 1.1, 5.02, color=RGBColor(0x3C,0x35,0x29), width=0.9)
rows = [
    ("08:40", "来源 A", "首发：事件是什么"),
    ("09:15", "来源 B", "跟进：市场如何反应"),
    ("10:02", "来源 C", "补充：各方如何回应"),
]
ys = [2.36, 3.32, 4.28]
for (t, src, head), y in zip(rows, ys):
    add_rect(s, 1.04, y + 0.08, 0.12, 0.12, fill=GOLD, line=None, rounded=True, radius=0.5)
    add_text(s, 0.72, y, 0.42, 0.22, t, font=LATIN, size=8.5, color=DIM)
    add_text(s, 1.38, y - 0.02, 4.4, 0.25, src, font=BODY, size=9.5, color=GOLD)
    add_text(s, 1.38, y + 0.28, 4.8, 0.35, head, font=DISPLAY, size=17, color=TEXT)
# bracket for same event
add_line(s, 5.98, 2.34, 5.98, 4.78, color=GOLD, width=0.6)
add_line(s, 5.82, 2.34, 5.98, 2.34, color=GOLD, width=0.6)
add_line(s, 5.82, 4.78, 5.98, 4.78, color=GOLD, width=0.6)
add_text(s, 5.55, 4.97, 1.15, 0.25, "同一事件", font=BODY, size=9.5, color=GOLD)
# divider
add_line(s, 7.05, 1.95, 7.05, 6.2, color=LINE, width=0.6)
# right copy
add_text(s, 7.38, 1.88, 5.0, 0.72, "RSS 解决汇聚，\nOnefold 解决归并。", font=DISPLAY, size=27, color=TEXT, line_spacing=1.08)
add_text(s, 7.38, 2.95, 1.9, 0.25, "重复阅读成本", font=BODY, size=11, color=GOLD)
add_text(s, 7.38, 3.23, 4.6, 0.55, "同一事实，被不同标题反复消费。", font=BODY, size=13.5, color=MUTED)
add_text(s, 7.38, 3.94, 1.9, 0.25, "判断成本", font=BODY, size=11, color=GOLD)
add_text(s, 7.38, 4.22, 4.6, 0.55, "用户还要自己判断，哪些报道说的是同一件事。", font=BODY, size=13.5, color=MUTED)
add_line(s, 7.38, 5.18, 11.72, 5.18, color=LINE, width=0.5)
add_text(s, 7.38, 5.43, 4.7, 0.9, "以文章为单位，用户逐条读；\n以事件为单位，一屏看完。", font=DISPLAY, size=18, color=TEXT, line_spacing=1.15)
add_text(s, 7.38, 6.48, 4.8, 0.25, "聚合的价值，应该停在归并这一层。", font=BODY, size=10.5, color=DIM)
add_notes(s, "【约 30 秒】同一件事出现时，媒体会从不同角度重复报道。RSS 和资讯客户端解决的是汇聚，用户还要自己判断哪些是同一件事，重复阅读成本仍然在。Onefold 把归并作为核心：以事件为单位，而不是以文章为单位。")

# --------------------------------------------------------------------- 03 scope
s = new_slide()
add_header(s, "02  /  范围", "把范围收窄：只做归并这一层", page="03")
add_text(s, 0.72, 1.78, 3.0, 0.25, "四个必须", font=BODY, size=9, color=GOLD)
goals = [
    ("01", "事件为单位", "首页只展示事件，文章收进详情。"),
    ("02", "生成有依据", "摘要、长文、问答都能回到原文。"),
    ("03", "打开就能读", "零注册、公开只读，先做桌面 Web。"),
    ("04", "成本可控", "模型只处理灰区；设计目标 ≤ 5 元/天。"),
]
for i, (num, title, desc) in enumerate(goals):
    y = 2.12 + i * 1.12
    add_text(s, 0.72, y, 0.5, 0.25, num, font=LATIN, size=11, color=GOLD)
    add_text(s, 1.28, y - 0.03, 4.8, 0.36, title, font=DISPLAY, size=18, color=TEXT)
    add_text(s, 1.28, y + 0.34, 5.0, 0.5, desc, font=BODY, size=12.5, color=MUTED)
# right panel
add_rect(s, 7.35, 1.78, 5.26, 4.75, fill=PANEL, line=LINE)
add_text(s, 7.65, 1.96, 4.2, 0.25, "先不做的五件事", font=BODY, size=9, color=GOLD)
nots = ["账号系统", "评论与社交", "移动端", "个性推荐", "全文翻译"]
for i, item in enumerate(nots):
    y = 2.4 + i * 0.62
    add_text(s, 7.65, y, 0.28, 0.25, "—", font=LATIN, size=10, color=DIM)
    add_text(s, 7.98, y - 0.02, 4.1, 0.32, item, font=BODY, size=14.5, color=MUTED)
    if i < len(nots) - 1:
        add_line(s, 7.65, y + 0.43, 12.18, y + 0.43, color=RGBColor(0x20,0x23,0x28), width=0.4)
add_text(s, 7.65, 5.72, 4.45, 0.55, "范围越窄，归并这一层越能做深。", font=DISPLAY, size=13.5, color=TEXT, italic=True)
add_notes(s, "【约 25 秒】范围上我们刻意收窄。必须做到四件事：事件级组织、生成有依据、零注册可读、成本可控。明确不做账号、评论、移动端、推荐和翻译。先把归并这一层做扎实。")

# --------------------------------------------------------------------- 04 pipeline
s = new_slide()
add_header(s, "03  /  方案", "每天 00:00，一条管道把 12 个源收成事件",
           "抓取、抽取、去重、合并、生成；每一步都能单独重跑。", page="04")
stages = [
    ("01", "抓取", "12 个 RSS 源\n定时与手动触发"),
    ("02", "抽取", "trafilatura\n正文不足回原文"),
    ("03", "去重", "SimHash 64 位\n汉明距离 ≤ 3"),
    ("04", "合并", "词面召回\n模型裁决灰区"),
    ("05", "生成", "摘要 / 长文\n每日简报"),
]
x0, w, gap = 0.72, 2.0, 0.38
for i, (num, title, desc) in enumerate(stages):
    x = x0 + i * (w + gap)
    add_rect(s, x, 1.96, w, 2.58, fill=PANEL, line=LINE, rounded=True, radius=0.03)
    # top accent
    add_line(s, x + 0.2, 2.18, x + 0.62, 2.18, color=GOLD, width=0.8)
    add_text(s, x + 0.18, 2.28, 0.5, 0.25, num, font=LATIN, size=9.5, color=GOLD)
    add_text(s, x + 0.18, 2.7, 1.65, 0.45, title, font=DISPLAY, size=22, color=TEXT)
    add_text(s, x + 0.18, 3.3, 1.62, 0.68, desc, font=BODY, size=11.5, color=MUTED, line_spacing=1.18)
    if i < len(stages) - 1:
        add_text(s, x + w + 0.06, 2.94, 0.26, 0.25, "→", font=LATIN, size=13, color=DIM, align=PP_ALIGN.CENTER)
add_text(s, 0.72, 4.82, 4.8, 0.25, "事件之后，继续做三件事", font=BODY, size=9, color=GOLD)
add_line(s, 0.72, 5.08, 12.60, 5.08, color=LINE, width=0.4)
after = [
    ("追踪", "新报道归入已有事件时记一次更新；长文只标 stale，按需重写。"),
    ("核查", "长文逐句回查，三档标记；点句看原文证据。"),
    ("追问", "只读本事件原文，答案带 [S1]，材料外直说没有。"),
]
for i, (title, desc) in enumerate(after):
    x = 0.72 + i * 4.0
    add_text(s, x, 5.27, 3.6, 0.4, title, font=DISPLAY, size=20, color=TEXT)
    add_text(s, x, 5.78, 3.35, 0.79, desc, font=BODY, size=11.5, color=MUTED, line_spacing=1.15)
add_text(s, 0.72, 6.55, 10.0, 0.25, "设计约束：单个源失败不影响其它源；无密钥或模型失败时，摘要降级为抽取式并标明来源。",
         font=BODY, size=9, color=DIM)
add_notes(s, "【约 35 秒】系统每天零点自动跑一条管道：抓取 12 个 RSS 源，抽取正文，SimHash 去重，再做事件合并，最后生成摘要、长文和每日简报。每一步都能单独重跑，失败有降级。事件之后还有追踪、核查和追问。")

# --------------------------------------------------------------------- 05 merge method
s = new_slide()
add_header(s, "04  /  方法", "合并判断：词面召回，模型只看灰区",
           "两段式阈值把成本和召回拆开：能便宜判断的，不交给模型。", page="05")
add_text(s, 0.9, 2.03, 8.6, 0.22, "标题 ×3 + 正文前 80 字，词面余弦相似度", font=BODY, size=9, color=DIM)
# bar segments
seg_y, seg_h = 2.32, 0.86
x_new, x_gray, x_direct = 0.9, 2.98, 6.82
w_new, w_gray, w_direct = 2.08, 3.84, 5.03
add_rect(s, x_new, seg_y, w_new, seg_h, fill=RGBColor(0x10,0x15,0x1B), line=LINE)
add_rect(s, x_gray, seg_y, w_gray, seg_h, fill=RGBColor(0x2B,0x23,0x16), line=RGBColor(0x5B,0x48,0x2A))
add_rect(s, x_direct, seg_y, w_direct, seg_h, fill=RGBColor(0x3A,0x2D,0x1C), line=RGBColor(0x7A,0x5B,0x31))
add_text(s, x_new + 0.18, seg_y + 0.13, w_new - 0.3, 0.3, "新建事件", font=DISPLAY, size=17, color=TEXT)
add_text(s, x_new + 0.18, seg_y + 0.50, w_new - 0.3, 0.22, "相似度 < 0.18", font=LATIN, size=9, color=MUTED)
add_text(s, x_gray + 0.18, seg_y + 0.13, w_gray - 0.3, 0.3, "模型二判", font=DISPLAY, size=17, color=TEXT)
add_text(s, x_gray + 0.18, seg_y + 0.50, w_gray - 0.3, 0.22, "0.18 – 0.50   是否同一件事", font=LATIN, size=9, color=GOLD)
add_text(s, x_direct + 0.18, seg_y + 0.13, w_direct - 0.3, 0.3, "直接并入", font=DISPLAY, size=17, color=TEXT)
add_text(s, x_direct + 0.18, seg_y + 0.50, w_direct - 0.3, 0.22, "相似度 ≥ 0.50", font=LATIN, size=9, color=MUTED)
# axis marks
for label, x in [("0", 0.9), ("0.18", 2.98), ("0.50", 6.82), ("1.00", 11.85)]:
    add_line(s, x, 3.2, x, 3.34, color=LINE, width=0.5)
    add_text(s, x - 0.15, 3.4, 0.55, 0.2, label, font=LATIN, size=8, color=DIM, align=PP_ALIGN.CENTER)
add_text(s, 0.72, 3.8, 11.6, 0.55, "同一件事换个说法，词面只有 0.2 左右；灰区交给模型补召回。",
         font=DISPLAY, size=17, color=TEXT)
# notes
notes = [
    ("怎么表示", "jieba 分词、语料内 IDF、稀疏向量；正文过长会混进站点模板，所以只取标题和开头。"),
    ("为什么两段", "词面向量便宜，但怕同义改写；模型判断准，但贵。只让它处理灰区。"),
    ("什么不合并", "早报、晚报、速览、周报等汇总稿不参与；时间窗 24 小时。"),
]
for i, (title, desc) in enumerate(notes):
    x = 0.72 + i * 4.0
    add_line(s, x, 4.36, x + 0.55, 4.36, color=GOLD, width=0.8)
    add_text(s, x, 4.48, 3.35, 0.3, title, font=BODY, size=11, color=GOLD)
    add_text(s, x, 4.82, 3.45, 1.05, desc, font=BODY, size=11.5, color=MUTED, line_spacing=1.18)
add_text(s, 0.72, 6.28, 11.5, 0.25, "阈值与时间窗存在主题配置里，换主题不用改代码。",
         font=BODY, size=9.5, color=DIM)
add_notes(s, "【约 45 秒】合并用两段式，不让大模型从头跑到尾。先把标题加权、正文前 80 字做成词面向量，余弦相似度 ≥0.50 直接并入；低于 0.18 新建事件；0.18 到 0.50 的灰区才请模型判断。这样既压住成本，也补上同义改写的召回。时间窗 24 小时；早报、晚报这种汇总稿不合并，避免把多件事并成一件。")

# --------------------------------------------------------------------- 06 trustworthy generation
s = new_slide()
add_header(s, "05  /  可信生成", "生成有边界：只写材料里的事，证据由系统回取",
           "同一套 evidence.py，支撑句级核查和事件内追问。", page="06")
rows = [
    ("写", "只写本事件材料里的事", "摘要、长文、每日简报。没有密钥或调用失败，降级为抽取式，并明确标注来源。"),
    ("核", "长文逐句回查，三档状态", "模型只选编号和状态；证据句子由后端按编号从原文取，模型不写引文。"),
    ("问", "只读本事件原文", "答案带 [S1] 角标，可点回原文；材料里没有的，直接说没有。"),
]
ys = [1.92, 2.92, 3.92]
for (ch, title, desc), y in zip(rows, ys):
    add_text(s, 0.72, y, 0.75, 0.72, ch, font=DISPLAY, size=34, color=GOLD)
    add_text(s, 1.52, y + 0.03, 5.95, 0.35, title, font=DISPLAY, size=17, color=TEXT)
    add_text(s, 1.52, y + 0.40, 5.95, 0.6, desc, font=BODY, size=11.5, color=MUTED, line_spacing=1.15)
    if ch != "问":
        add_line(s, 1.52, y + 0.83, 7.25, y + 0.83, color=RGBColor(0x21,0x24,0x29), width=0.4)
add_text(s, 0.72, 5.45, 6.45, 0.7, "引文不由模型写，\n所以引文不会编造。", font=DISPLAY, size=23, color=TEXT, line_spacing=1.1)
# right example panel
add_rect(s, 8.18, 1.88, 4.4, 4.4, fill=PANEL, line=LINE, rounded=True, radius=0.025)
add_text(s, 8.46, 2.05, 3.0, 0.24, "一次真实核查", font=BODY, size=9, color=GOLD)
add_text(s, 8.46, 2.30, 1.35, 0.95, "31", font=SERIF, size=58, color=TEXT)
add_text(s, 9.62, 2.56, 2.55, 0.55, "句长文\n逐句核查", font=BODY, size=11, color=MUTED, line_spacing=1.2)
add_line(s, 8.46, 3.4, 12.22, 3.4, color=LINE, width=0.5)
stats = [("20", "有直接依据", GOLD), ("9", "部分依据", BLUE), ("2", "没找到依据", CORAL)]
for i, (num, label, col) in enumerate(stats):
    y = 3.6 + i * 0.64
    add_text(s, 8.46, y, 0.8, 0.35, num, font=SERIF, size=24, color=col)
    add_text(s, 9.22, y + 0.08, 2.8, 0.28, label, font=BODY, size=12, color=TEXT)
add_text(s, 8.46, 5.65, 3.55, 0.34, "把依据强弱摊开，而不是只给通过或不通过。", font=BODY, size=9.5, color=DIM)
add_text(s, 0.72, 6.66, 7.0, 0.22, "示例来自 v0.3 事件页；不是整体准确率。", font=BODY, size=8.5, color=DIM)
add_notes(s, "【约 45 秒】生成环节的核心是约束。摘要和长文只允许使用本事件原文；长文逐句核查，模型只选证据编号和状态，引文由后端按编号回原文取，所以引文不会编造。追问同样只读本事件原文，没有依据就直说没有。例子中 31 句话，20 句有直接依据，9 句部分依据，2 句没有找到依据，系统会把它们标出来。")

# --------------------------------------------------------------------- 07 implementation
s = new_slide()
add_header(s, "06  /  实现", "实现：单机跑通，证据层贯穿三个功能", page="07")
add_text(s, 0.72, 1.8, 4.0, 0.24, "运行链路", font=BODY, size=9, color=GOLD)
bands = [
    ("前端", "React 19 · TypeScript · Vite", "路由 / 搜索 / 管理 / 阈值实验台"),
    ("接口", "FastAPI · SQLModel", "X-Admin-Token 鉴权 · IP 与全局限流"),
    ("数据", "SQLite WAL · FTS5 · jieba", "预分词检索 · 快照导出"),
    ("模型", "DeepSeek chat", "摘要 / 长文 / 简报 · 灰区裁决"),
]
for i, (label, main, sub) in enumerate(bands):
    y = 2.1 + i * 1.12
    add_rect(s, 0.72, y, 6.55, 0.94, fill=PANEL if i % 2 == 0 else RGBColor(0x0C,0x0E,0x11), line=LINE, rounded=True, radius=0.03)
    add_text(s, 0.98, y + 0.14, 0.8, 0.25, label, font=BODY, size=9, color=GOLD)
    add_text(s, 1.65, y + 0.12, 5.2, 0.3, main, font=BODY, size=13.5, color=TEXT)
    add_text(s, 1.65, y + 0.47, 5.2, 0.26, sub, font=BODY, size=10.5, color=MUTED)
    if i < len(bands) - 1:
        add_text(s, 3.9, y + 0.94, 0.3, 0.17, "↓", font=LATIN, size=9, color=DIM, align=PP_ALIGN.CENTER)
add_text(s, 0.72, 6.55, 6.3, 0.22, "部署：Nginx 静态托管 + uvicorn，单机。", font=BODY, size=9, color=DIM)
# right guardrails
add_rect(s, 7.68, 1.78, 4.93, 4.62, fill=PANEL, line=LINE, rounded=True, radius=0.025)
add_text(s, 7.96, 1.96, 3.5, 0.25, "四条护栏", font=BODY, size=9, color=GOLD)
guards = [
    ("写", "写操作要 Token，公开接口只读。"),
    ("省", "按需生成：总开关 + 每日额度 + 同事件去重。"),
    ("轻", "无账号，收藏和已读存 localStorage，可导出 JSON。"),
    ("稳", "摘要失败降级为抽取式，并明确标注来源。"),
]
for i, (ch, desc) in enumerate(guards):
    y = 2.32 + i * 0.96
    add_text(s, 7.96, y, 0.35, 0.3, ch, font=DISPLAY, size=18, color=GOLD)
    add_text(s, 8.46, y + 0.02, 3.65, 0.62, desc, font=BODY, size=11.5, color=MUTED, line_spacing=1.16)
    if i < 3:
        add_line(s, 7.96, y + 0.78, 12.28, y + 0.78, color=RGBColor(0x20,0x23,0x28), width=0.4)
add_notes(s, "【约 30 秒】实现上，前端 React，后端 FastAPI，SQLite 存业务和检索，DeepSeek 负责灰区判断和生成。几条护栏：公开只读，写操作要 Token；收藏和已读放浏览器，换取零注册；按需生成有总开关、每日额度和同事件去重，避免成本失控。")

# --------------------------------------------------------------------- 08 product home
s = new_slide()
add_header(s, "07  /  产品", "打开就是事件流，一屏读完今天",
           "先看今天发生了什么，再决定读哪一件。", page="08")
pic = s.shapes.add_picture(os.path.join(ASSET, "home_crop.jpg"), Inches(0.72), Inches(1.74), width=Inches(6.6))
pic.line.color.rgb = LINE
pic.line.width = Pt(0.75)
# right copy
items = [
    ("01", "每日简报", "每天 5–7 件事，350–550 字，放在首页顶部。"),
    ("02", "事件流", "按天分组，标题加一句话摘要，再标来源数。"),
    ("03", "今日概览", "事件数、来源数、最后更新时间，一眼可见。"),
]
for i, (num, title, desc) in enumerate(items):
    y = 1.88 + i * 1.4
    add_text(s, 7.78, y, 0.55, 0.25, num, font=LATIN, size=10, color=GOLD)
    add_text(s, 8.38, y - 0.04, 3.95, 0.38, title, font=DISPLAY, size=21, color=TEXT)
    add_text(s, 8.38, y + 0.4, 3.95, 0.6, desc, font=BODY, size=12, color=MUTED, line_spacing=1.15)
add_line(s, 7.78, 6.05, 12.2, 6.05, color=LINE, width=0.5)
add_text(s, 7.78, 6.2, 4.3, 0.35, "同一屏里，先看事件，再看来源。", font=DISPLAY, size=12.5, color=GOLD, italic=True)
add_notes(s, "【约 25 秒】产品打开就是事件流。顶部是每天 5 到 7 件事的简报，下面是按天分组的事件，每个事件有一句话摘要和来源数，右侧是今日概览。")

# --------------------------------------------------------------------- 09 product detail
s = new_slide()
add_header(s, "07  /  产品", "一屏读完，也能追问到底",
           "四个入口，围绕同一个事件。", page="09")
pic = s.shapes.add_picture(os.path.join(ASSET, "event_crop.jpg"), Inches(0.72), Inches(1.74), width=Inches(6.18))
pic.line.color.rgb = LINE
pic.line.width = Pt(0.75)
items = [
    ("01", "AI 长文", "多源合成，默认打开；一屏读完，不用来回跳原文。"),
    ("02", "事件进展", "新报道归入事件时记一次更新；长文只标 stale。"),
    ("03", "来源对照", "同一事件的多家报道并列，差异直接看见。"),
    ("04", "追问", "答案带引用；材料里没有的，直接说没有。"),
]
for i, (num, title, desc) in enumerate(items):
    y = 1.82 + i * 1.1
    add_text(s, 7.28, y, 0.5, 0.22, num, font=LATIN, size=9.5, color=GOLD)
    add_text(s, 7.82, y - 0.04, 4.5, 0.35, title, font=DISPLAY, size=18, color=TEXT)
    add_text(s, 7.82, y + 0.33, 4.45, 0.45, desc, font=BODY, size=11.5, color=MUTED, line_spacing=1.15)
add_line(s, 7.28, 6.17, 12.2, 6.17, color=LINE, width=0.5)
add_text(s, 7.28, 6.3, 4.4, 0.3, "读到哪一步，都能回到原文。", font=DISPLAY, size=12, color=GOLD, italic=True)
add_notes(s, "【约 30 秒】点开事件，可以在 AI 长文、事件进展、来源对照、追问之间切换。长文一屏读完，进展看同一事件后来补了什么，来源对照看各家怎么说，追问能给带引用的答案。")

# --------------------------------------------------------------------- 10 results
s = new_slide()
add_header(s, "08  /  验证", "工程链路已跑通，研究评测还要再走一步",
           "这些数字用于证明系统链路，不作为论文最终评测结论。", page="10")
add_text(s, 0.72, 1.88, 3.2, 0.25, "工程上已跑通", font=BODY, size=9, color=GOLD)
metrics = [
    ("26", "项测试通过", "pytest，覆盖聚类、长文、追踪、核查、追问"),
    ("12", "个 RSS 源", "本地样例库 149 篇文章、132 个事件"),
    ("41.8s", "33 条摘要", "约 ¥0.016；失败时降级为抽取式"),
    ("¥0.006", "每篇长文", "开发期实测；句级核查约 ¥0.017/篇"),
]
for i, (num, label, desc) in enumerate(metrics):
    col, row = i % 2, i // 2
    x = 0.72 + col * 3.32
    y = 2.25 + row * 1.68
    add_text(s, x, y, 3.1, 0.65, num, font=SERIF, size=34, color=TEXT)
    add_text(s, x, y + 0.68, 3.0, 0.3, label, font=BODY, size=11.5, color=GOLD)
    add_text(s, x, y + 1.02, 2.95, 0.52, desc, font=BODY, size=9.5, color=MUTED, line_spacing=1.1)
# right panel
add_rect(s, 7.22, 1.78, 5.38, 4.5, fill=PANEL, line=LINE, rounded=True, radius=0.025)
add_text(s, 7.52, 1.96, 3.2, 0.25, "研究上还要补", font=BODY, size=9, color=BLUE)
add_text(s, 7.52, 2.28, 4.6, 0.55, "F1 1.00 还不能当结论", font=DISPLAY, size=23, color=TEXT)
add_text(s, 7.52, 2.88, 4.55, 1.3, "当前 84 对候选、64 对标注来自开发夹具，正例太容易，曲线偏乐观。它验证了链路，不等于模型效果。",
         font=BODY, size=11.5, color=MUTED, line_spacing=1.18)
add_line(s, 7.52, 4.22, 12.28, 4.22, color=LINE, width=0.4)
add_text(s, 7.52, 4.38, 4.5, 0.28, "下一步", font=BODY, size=9, color=GOLD)
add_text(s, 7.52, 4.68, 4.55, 0.64, "至少 150 对人工标注，正例不少于 30%；双人独立标注 + Kappa。",
         font=BODY, size=11.5, color=TEXT, line_spacing=1.15)
add_text(s, 7.52, 5.36, 4.55, 0.64, "报告 P/R/F1 曲线、选定阈值及相邻档位的敏感性。",
         font=BODY, size=11.5, color=MUTED, line_spacing=1.15)
add_text(s, 0.72, 6.52, 11.6, 0.22, "样例库抓取于 2026-11-08 至 11-11；费用为开发期记录，不是长期均值。",
         font=BODY, size=8.5, color=DIM)
add_notes(s, "【约 35 秒】工程上已经跑通：26 项测试全过，12 个源，本地样例库 149 篇文章聚成 132 个事件；33 条摘要 41.8 秒、约 1.6 分钱。但研究评测还没完成：当前 84 对候选、64 对标注是夹具，F1 1.0 不能当结论，需要换成人工标注，建议至少 150 对并做双人标注和 Kappa。")

# --------------------------------------------------------------------- 11 limits
s = new_slide()
add_header(s, "09  /  边界", "边界清楚，下一步才具体", page="11")
add_text(s, 0.72, 1.82, 3.0, 0.25, "当前边界", font=BODY, size=9, color=GOLD)
add_text(s, 7.0, 1.82, 3.0, 0.25, "下一步", font=BODY, size=9, color=GOLD)
add_line(s, 6.64, 1.82, 6.64, 6.1, color=LINE, width=0.6)
left = [
    ("跨语言", "中英文同一件事，词面向量接不住；当前不做翻译，是取舍。"),
    ("同义改写", "标题措辞完全不同时可能漏；灰区模型只补一部分。"),
    ("人工纠错", "合并跨多次提交，尚非一个事务；极端失败会留下中间状态。"),
    ("评测样本", "正例来自夹具，样本少且偏容易。"),
]
right = [
    ("召回", "语义向量 + 灰区模型，先补同义改写。"),
    ("评测", "扩到至少 150 对，双人标注，报告 Kappa。"),
    ("一致性", "合并与拆分放进单事务，加同主题校验。"),
    ("运行", "连续跑 1–2 周，看成本、失败率、人工纠错量。"),
]
for i, (title, desc) in enumerate(left):
    y = 2.2 + i * 0.96
    add_text(s, 0.72, y, 2.3, 0.32, title, font=DISPLAY, size=16, color=TEXT)
    add_text(s, 0.72, y + 0.33, 5.45, 0.52, desc, font=BODY, size=11, color=MUTED, line_spacing=1.1)
for i, (title, desc) in enumerate(right):
    y = 2.2 + i * 0.96
    add_text(s, 7.0, y, 2.3, 0.32, title, font=DISPLAY, size=16, color=TEXT)
    add_text(s, 7.0, y + 0.33, 5.35, 0.52, desc, font=BODY, size=11, color=MUTED, line_spacing=1.1)
add_text(s, 0.72, 6.36, 10.8, 0.25, "边界写清楚，下一步就不会含糊。", font=BODY, size=9.5, color=DIM)
add_notes(s, "【约 25 秒】边界也很清楚：跨语言、同义改写、评测规模、人工合并事务化都还要补。下一步会做语义召回、标注扩充、事务与同主题校验。")

# --------------------------------------------------------------------- 12 closing
s = new_slide(cover=True)
add_text(s, 0.72, 1.48, 2.2, 0.28, "Q & A", font=LATIN, size=11, color=GOLD)
add_text(s, 0.72, 1.92, 10.8, 1.75, "把多源报道，\n收成一个可信的事件。", font=DISPLAY, size=46, color=TEXT, line_spacing=1.12)
add_text(s, 0.75, 3.95, 8.8, 0.4, "谢谢，请各位老师批评指正。", font=BODY, size=20, color=MUTED)
add_line(s, 0.75, 4.83, 3.6, 4.83, color=GOLD, width=1.0)
add_text(s, 0.75, 5.05, 6.0, 0.24, "答辩人  郭宇杰", font=BODY, size=11.5, color=TEXT)
add_text(s, 0.75, 5.37, 6.0, 0.24, "成都锦城学院 · 计算机与软件学院", font=BODY, size=11.5, color=MUTED)
add_text(s, 0.75, 6.45, 8.5, 0.25, "事件合并   /   证据生成   /   可核查阅读", font=BODY, size=9.5, color=GOLD)
# huge translucent watermark
add_text(s, 9.35, 4.9, 3.6, 2.2, "归一", font=DISPLAY, size=110, color=RGBColor(0x18,0x18,0x1B), align=PP_ALIGN.RIGHT)
add_notes(s, "【约 10 秒】以上就是我的汇报。谢谢各位老师，请批评指正。")

# --------------------------------------------------------------------- 13 appendix
s = new_slide()
add_header(s, "附录  /  答辩参考", "四个可能被追问的问题", page="A")
qa = [
    ("为什么不用向量数据库 / Embedding？",
     "当前 12 个源、百级文章，单机 SQLite + FTS5 + 词面向量够用，部署更轻。Embedding 能补同义召回，已放进下一步。"),
    ("怎么防止模型编造？",
     "生成只读本事件原文；长文逐句核查；证据由后端按编号取原文；追问只给带引用的答案。引文不交给模型写。"),
    ("F1 到 0.8 了吗？",
     "目前没有可写入论文的结论。夹具上的 F1 1.0 太乐观，只能验证链路。下一步做至少 150 对人工标注，报告 P/R/F1 曲线和阈值敏感性。"),
    ("为什么不做登录和移动端？",
     "目标是打开即读；登录会破坏零注册体验，移动端会分散桌面打磨。收藏/已读用 localStorage，导出 JSON 兜底。"),
]
for i, (q, a) in enumerate(qa):
    y = 1.82 + i * 1.2
    add_text(s, 0.72, y + 0.02, 0.35, 0.25, f"0{i+1}", font=LATIN, size=9, color=GOLD)
    add_text(s, 1.15, y, 4.0, 0.4, q, font=DISPLAY, size=14.5, color=TEXT)
    add_text(s, 5.2, y - 0.01, 7.3, 0.83, a, font=BODY, size=10.5, color=MUTED, line_spacing=1.12)
    if i < len(qa) - 1:
        add_line(s, 0.72, y + 0.93, 12.52, y + 0.93, color=LINE, width=0.4)
add_text(s, 0.72, 6.55, 10.5, 0.22, "答辩参考页，不计入 5 分钟主汇报。", font=BODY, size=8.5, color=DIM)
add_notes(s, "此页为答辩问答参考，不计入 5 分钟主汇报。")

# ---------------------------------------------------------------- save
out = "Onefold_归一_答辩_5分钟.pptx"
prs.save(out)
print("saved", out, "slides", len(prs.slides))
