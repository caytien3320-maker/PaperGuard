"""Create two unrelated, fully synthetic journal-routing fixtures, offline, without overwrite."""
from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import os
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas


ROOT = Path(__file__).resolve().parents[1]
FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
DATA = (350, 342, 336, 332, 330)


def figure():
    img = Image.new("RGB", (1560, 430), "white")
    g = ImageDraw.Draw(img)
    fnt = ImageFont.truetype(str(FONTS/"arial.ttf"), 36)
    for t in range(330, 351, 5):
        y = 329-(t-330)*14
        g.line((110, y, 1450, y), "#D4DFE3", 3)
        g.text((91, y), str(t), font=fnt, fill="#334B57", anchor="rm")
    points = [(125+i*325, 329-(v-330)*14) for i, v in enumerate(DATA)]
    g.line(points, fill="#157469", width=9)
    for i, (x, y) in enumerate(points):
        g.ellipse((x-13, y-13, x+13, y+13), fill="#157469")
        g.text((x, 379), str(i), font=fnt, anchor="mm", fill="#334B57")
    buf = BytesIO()
    img.save(buf, "PNG", dpi=(300, 300))
    buf.seek(0)
    return buf


def manuscript():
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Mm(26)
    sec.top_margin = sec.bottom_margin = Mm(21)
    sec._sectPr.find(qn("w:cols")).set(qn("w:num"), "1")
    props = doc.core_properties
    props.author, props.last_modified_by = "", ""
    props.title = "Temperature along a simulated cooling channel"
    props.created = props.modified = datetime(2025, 1, 1, tzinfo=timezone.utc)
    for style, pts, color in [("Normal", 10.5, "222B33"), ("Title", 19, "172E39"),
                              ("Heading 1", 13, "155F58"), ("Caption", 9, "304D59"),
                              ("Author", 10, "516774"), ("Bibliography", 9.5, "222B33")]:
        st = doc.styles[style] if style in doc.styles else doc.styles.add_style(style, WD_STYLE_TYPE.PARAGRAPH)
        st.font.name, st.font.size = "Arial", Pt(pts)
        st.font.color.rgb = RGBColor.from_string(color)
        st.paragraph_format.line_spacing = 1.08
        st.paragraph_format.space_after = Pt(5)
        st.paragraph_format.space_before = Pt(5 if style == "Heading 1" else 0)
        if style == "Caption":
            st.font.italic = False
    doc.add_paragraph("Submitted to: PLOS ONE")
    doc.add_heading(props.title, 0)
    doc.add_paragraph("Mira Vale and Rowan Field  |  Fictional authors", style="Author")
    doc.add_paragraph("Synthetic demo. No submission was made. The companion two-column sample is a "
                      "simulated layout and does not represent the journal’s publication style.", style="Author")
    doc.add_heading("Abstract", 1)
    doc.add_paragraph("Five prescribed temperatures illustrate a cooling profile along a hypothetical "
                      "channel. The inlet is set to 350 K and the outlet to 330 K. This example tests whether "
                      "a formatting pass preserves the numerical values, figure and table.")
    doc.add_paragraph("Keywords: synthetic data, cooling channel, document verification")
    doc.add_heading("1  Methods", 1)
    doc.add_paragraph("We placed five stations at equal intervals along a notional channel [1]. The values "
                      "are fixed inputs, not measurements. Figure 1 shows the temperature in kelvin at each station.")
    p = doc.add_paragraph()
    p.alignment = Align.CENTER
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(figure(), width=Mm(130))
    doc.add_paragraph("Figure 1. Prescribed temperature (K) versus station number.", style="Caption")
    doc.add_heading("2  Results", 1)
    doc.add_paragraph("The largest drop, 8 K, occurs between stations 0 and 1. Table 1 lists the two "
                      "endpoints and the midpoint. The ratio in the final column is the station number divided by four [2].")
    doc.add_paragraph("Table 1. Selected stations and normalized positions.", style="Caption")
    tab = doc.add_table(rows=4, cols=3)
    tab.style = "Table Grid"
    for tr, values in zip(tab.rows, [("Station", "Temperature (K)", "Position ratio"),
                                    ("0", "350", "0.000"), ("2", "336", "0.500"), ("4", "330", "1.000")]):
        for cell, value in zip(tr.cells, values):
            cell.text = value
            cell.paragraphs[0].paragraph_format.space_after = Pt(0)
    doc.add_heading("References", 1)
    doc.add_paragraph("1. Vale M. Channel stations. Fictional demo record A. 2025.", style="Bibliography")
    doc.add_paragraph("2. Field R. Normalized position. Fictional demo record B. 2025.", style="Bibliography")
    footer = sec.footer.paragraphs[0]
    footer.alignment = Align.CENTER
    footer.add_run("Synthetic demo   /   ")
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), " PAGE ")
    footer._p.append(field)
    raw, fixed = BytesIO(), BytesIO()
    doc.save(raw)
    # Normalize ZIP member timestamps so repeated runs on the same runtime are byte-for-byte identical.
    with ZipFile(raw) as source, ZipFile(fixed, "w") as dest:
        for name in source.namelist():
            dest.writestr(ZipInfo(name, (2025, 1, 1, 0, 0, 0)), source.read(name), compress_type=ZIP_DEFLATED)
    return fixed.getvalue()


def sample():
    for name, filename in (("Text", "times.ttf"), ("Title", "timesbd.ttf"),
                           ("Sans", "arial.ttf"), ("SansBold", "arialbd.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(FONTS/filename)))
    buf = BytesIO()
    c = Canvas(buf, pagesize=A4, invariant=1, pageCompression=1)
    c.setTitle("Synthetic two-column layout for local testing")
    c.setAuthor("PaperGuard demo")
    width, height = A4
    margin, gap = 51, 24
    col = (width-2*margin-gap)/2
    xs = (margin, margin+col+gap)
    ink, teal, soft = "#172E39", "#0B6964", "#526571"

    def text(x, y, content, font="Text", size=10, color=ink, right=False):
        assert pdfmetrics.stringWidth(content, font, size) < width-2*margin+1
        c.setFillColor(HexColor(color))
        c.setFont(font, size)
        (c.drawRightString if right else c.drawString)(x, y, content)

    def rule(x, y, span, tone="#C1D1D4", thickness=.65):
        c.setStrokeColor(HexColor(tone))
        c.setLineWidth(thickness)
        c.line(x, y, x+span, y)

    def frame(page):
        text(margin, height-38, "PLOS ONE", "SansBold", 13, teal)
        text(width-margin, height-38, "SYNTHETIC DEMO    /    LOCAL LAYOUT STUDY", "SansBold", 8, soft, True)
        rule(margin, height-49, width-2*margin, teal, 1.2)
        rule(margin, 48, width-2*margin)
        text(margin, 32, "Simulated two-column layout. This is not the journal’s publication style.", "Sans", 8.3, soft)
        text(width-margin, 32, f"{page}   /   2", "SansBold", 9, teal, True)

    def group(i, y, title, *paras):
        x = xs[i]
        text(x, y, title, "Title", 13, teal)
        y -= 18
        for p in paras:
            lines = simpleSplit(p, "Text", 11, col)
            if len(lines) > 1 and len(lines[-1]) < 10:
                words = lines[-2].split()
                if len(words) > 3:
                    lines[-2] = " ".join(words[:-2])
                    lines[-1] = " ".join(words[-2:]+[lines[-1]])
            for line in lines:
                text(x, y, line, "Text", 11)
                y -= 15.3
            y -= 6
        return y-7

    frame(1)
    text(margin, 755, "Sampling a light signal at fixed intervals", "Title", 23)
    text(margin, 732, "Avery Fen and Robin Mallard     /     Fictional authors", "Sans", 10, soft)
    text(margin, 709, "All observations and citations in this example are fictional.", "Sans", 9, teal)
    rule(margin, 692, width-2*margin)
    y = group(0, 667, "Abstract",
              "When a light source changes between observations, the time of sampling can affect the recorded peak. "
              "We constructed a short series of brightness values and retained every second measurement. The complete "
              "series peaks at 84 units. A sample beginning at the first reading reaches only 70 units, while the "
              "sample beginning at the next reading retains the peak. The example shows why the time of the first "
              "observation matters even when the interval stays fixed.")
    y = group(0, y, "1  Introduction",
              "Consider a small lamp that brightens and fades over a few seconds. A recorder collects one value at a "
              "time. The intervals between readings can be perfectly regular and still leave the brightest moment unobserved.",
              "Our question concerns the timing of that recorder. We use the same signal for each comparison so that "
              "a change in the recorded maximum can be traced to the choice of samples. The input is a sequence of nine "
              "numbers rather than a trace from a physical instrument [1].")
    y = group(0, y, "Purpose of the example",
              "The exercise separates the order of observations from the height of the signal. Its short duration lets a "
              "reader reconstruct both samples by hand. No assumptions about a detector or a particular light source "
              "are needed to follow the calculation.",
              "We report the complete series alongside each sample. A time label identifies each reading even "
              "when two observations share the same brightness.")
    ends = [y]
    y = group(1, 667, "2  Methods",
              "The source series contains one reading per second from zero to eight seconds. In chronological order, "
              "the readings are 20, 35, 50, 84, 70, 55, 42, 30 and 20 relative units. The values were chosen to make "
              "the peak easy to identify without interpolation.",
              "Each reading has a unique integer time. We retain that time when a value is selected, so the two series "
              "can be placed on the same horizontal axis. A value of 20 at the end of the series is distinct from the "
              "initial reading of 20.")
    y = group(1, y, "Sampling rule",
              "The first sample uses the readings at even times. The second uses readings at odd times. Both have a "
              "spacing of two seconds. The first sample includes the two endpoints and therefore has one more "
              "observation than the second [2].",
              "For each sample, we identify the largest retained value and record the time at which it occurs. To "
              "calculate the difference from the complete series, we subtract the sample maximum from 84.")
    y = group(1, y, "Checks on the calculation",
              "We compare the two lists of times before evaluating the maxima. No observation appears twice, and the "
              "union of the two lists recovers all nine times. This check prevents a duplicated endpoint from silently "
              "changing the size of either sample.",
              "Finally, we check that each sample peak occurs at a retained time. This distinguishes an observed "
              "value from one inferred between readings.")
    ends.append(y)
    c.showPage()
    frame(2)
    y = group(0, 763, "3  Results",
              "The complete signal reaches its maximum at three seconds. The even sample misses that reading and "
              "peaks one second later. The odd sample includes the full peak. Figure 1 locates the two maxima on the "
              "original time axis.")
    x = margin
    top = y-5
    text(x, top, "Brightness in relative units", "SansBold", 8, soft)
    for v in (20, 40, 60, 80):
        yy = top-119+(v-20)*1.42
        rule(x+19, yy, col-23)
        text(x+14, yy-2.5, str(v), "Sans", 7.6, soft, True)
    points = [(x+22+j*(col-29)/8, top-119+(v-20)*1.42) for j,v in enumerate((20,35,50,84,70,55,42,30,20))]
    c.setStrokeColor(HexColor(teal))
    c.setLineWidth(1.6)
    c.setFillColor(HexColor(teal))
    for a,b in zip(points, points[1:]):
        c.line(*a, *b)
    for j,(px,py) in enumerate(points):
        c.setFillColor(HexColor(teal if j != 3 else "#BF5726"))
        c.circle(px,py,2.65,fill=1,stroke=0)
        text(px-2, top-133, str(j), "Sans", 7.5, soft)
    text(x+col-3, top-147, "Time (s)", "Sans", 7.6, soft, True)
    text(x, top-166, "Figure 1. The full signal peaks at 3 s.", "SansBold", 8.4)
    y = group(0, top-198, "Peak differences",
              "The even sample falls 14 units below the complete maximum. The difference for the odd sample is zero. "
              "Table 1 lists each sample alongside the complete sequence.")
    text(x, y, "Table 1. Reading counts and observed peaks.", "SansBold", 8.4)
    rule(x, y-9, col, teal, 1)
    for j,fields in enumerate([("Series","Count","Peak","Time (s)"), ("Full","9","84","3"),
                               ("Even","5","70","4"), ("Odd","4","84","3")]):
        for k,(label, offset) in enumerate(zip(fields,[0,104,157,col-4])):
            text(x+offset,y-23-j*19,label,"SansBold" if j == 0 else "Text",8.2 if j == 0 else 10,ink,bool(k))
    rule(x,y-29,col)
    rule(x,y-88,col,teal,1)
    y = group(0, y-117, "Reconstruction",
              "Sorting the retained values by their original times restores the sequence exactly. This also restores "
              "the two boundary readings, which would be indistinguishable if the time labels were discarded.")
    ends.append(y)
    y = group(1, 763, "4  Discussion",
              "Two records of the same signal can support different descriptions of its peak. Here the even sample "
              "suggests a lower, later maximum. The odd sample agrees with the complete record because one of its "
              "observation times happens to coincide with the brightest reading.",
              "Changing the starting point also changes which end of the record is observed. This matters when a summary "
              "statistic depends on the first or last value. A useful comparison therefore records the sample times "
              "alongside the interval and the number of observations.")
    y = group(1, y, "Limitations",
              "This constructed sequence covers a single rise and fall. It gives no estimate of the typical error for "
              "a real instrument. A different signal could have a broad plateau, several peaks or a maximum between "
              "the integer time points.",
              "Neither sample establishes what happens between observations. The line in Figure 1 simply connects "
              "adjacent values to show their order. It is not an estimate of a continuous physical process.")
    y = group(1, y, "5  Conclusion",
              "In this example, shifting the first sample by a second changes the observed peak by 14 units. Stating "
              "both the interval and the start time makes the comparison reproducible.")
    y = group(1, y, "Data availability",
              "All nine fictional values are provided in the methods section. No external files are needed.")
    y = group(1, y, "References",
              "[1] Fen A. Nine light readings. Fictional demo record A. 2025.",
              "[2] Mallard R. Alternate samples. Fictional demo record B. 2025.")
    ends.append(y)
    if min(ends) < 49:
        raise ValueError(f"Insufficient footer clearance: {ends}")
    c.showPage()
    c.save()
    return buf.getvalue()


def main():
    sys.path.insert(0, str(ROOT))
    from core import guard, manuscript as reader, sample_pdf
    guard.offline()
    folder = ROOT/"examples"
    folder.mkdir(exist_ok=True)
    one, two = folder/"单栏原稿.docx", folder/"双栏样刊.pdf"
    if one.exists() or two.exists():
        raise FileExistsError("示例已存在，不覆盖。")
    a, b = manuscript(), sample()
    with one.open("xb") as fh:
        fh.write(a)
    with two.open("xb") as fh:
        fh.write(b)
    for result, n in [(reader.detect(one), 1), (sample_pdf.analyze(two), 2)]:
        if result["journal"] != "PLOS ONE" or result["columns"] != n:
            raise RuntimeError("样例期刊或栏数识别未通过。")
        print(result)


if __name__ == "__main__":
    main()
