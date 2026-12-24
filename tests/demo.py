"""Create a pair of synthetic DOCX documents; never consumes user files."""
from pathlib import Path
from docx import Document
from docx.shared import Pt, Mm
from docx.oxml import OxmlElement as X
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH as A
from PIL import Image, ImageDraw
import io,sys
def picture():
    im=Image.new('RGB',(1200,305),'#f6f4ed')
    d=ImageDraw.Draw(im)
    for i in range(5):
        d.line((80,30+i*57,1135,30+i*57),fill='#d3d7d6',width=2)
    for i,c in enumerate(['#226d68','#be6242']):
        pts=[(80+j*115,int(220-j*(13+6*i)+((j%3)*9)+i*27)) for j in range(10)]
        d.line(pts,fill=c,width=5)
        for x,y in pts:d.ellipse((x-7,y-7,x+7,y+7),fill=c)
    buf=io.BytesIO();im.save(buf,format='PNG');return buf

def example(root,large=0):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    files=[]
    for tmpl in (False,True):
        d=Document();s=d.sections[0]
        s.page_height=Mm(297);s.page_width=Mm(210)
        s.left_margin=s.right_margin=Mm(24 if tmpl else 31)
        s.top_margin=s.bottom_margin=Mm(23 if tmpl else 20)
        for sty,sz,cn in [('Normal',12,'宋体'),('Title',20,'黑体'),('Heading 1',16,'黑体'),('Heading 2',14,'黑体'),('Caption',10.5,'宋体'),('bibliography',10.5,'宋体')]:
            if sty not in d.styles:d.styles.add_style(sty,1)
            st=d.styles[sty];st.font.name='Times New Roman' if tmpl else 'Arial'
            st.font.size=Pt(sz if tmpl else 10)
            r=st.element.get_or_add_rPr().rFonts
            for a in list(r.attrib):
                if 'theme' in a.lower():del r.attrib[a]
            r.set(qn('w:eastAsia'),cn if tmpl else '微软雅黑')
            st.paragraph_format.space_after=Pt(4 if tmpl else 7)
            st.paragraph_format.line_spacing=1.25 if tmpl else 1.0
            if sty in ['Title','Caption']:st.paragraph_format.alignment=A.CENTER if tmpl else A.LEFT
            if sty=='Normal' and tmpl:st.paragraph_format.first_line_indent=Pt(24)
            if sty=='bibliography' and tmpl:
                st.paragraph_format.left_indent=Pt(18);st.paragraph_format.first_line_indent=Pt(-18)
        f=s.footer.paragraphs[0];f.alignment=A.CENTER
        n=X('w:fldSimple');n.set(qn('w:instr'),' PAGE ');f._p.append(n)
        d.add_heading('示例题目（模板专用，不可复制）' if tmpl else '温度与传热特性研究',0)
        d.add_heading('摘要',1)
        d.add_paragraph('此处为摘要样例。' if tmpl else '以模拟数据演示排版核验。实验温度为 350 K，样本均值为 0.500。')
        d.add_paragraph('关键词：传热，测试')
        d.add_heading('1  研究方法',1)
        d.add_heading('1.1  计算条件',2)
        p=d.add_paragraph('正文格式样本。' if tmpl else 'The reference temperature was 350 K. 参见图 1 和表 1，结果见文献 [1]。')
        p.add_run(' Re').italic=True
        p.add_run('0').font.subscript=True
        bk=X('w:bookmarkStart');bk.set(qn('w:id'),'2');bk.set(qn('w:name'),'test');p._p.append(bk)
        bk=X('w:bookmarkEnd');bk.set(qn('w:id'),'2');p._p.append(bk)
        eq=d.add_paragraph()
        m=X('m:oMath');r=X('m:r');t=X('m:t');t.text='Q = h A ΔT';r.append(t);m.append(r);eq._p.append(m)
        for i,mm in enumerate((101.6,50.8),1):
            d.add_picture(picture(),width=Mm(mm))
            if tmpl:d.paragraphs[-1].alignment=A.CENTER
            d.add_paragraph('图 '+str(i)+'  排版尺寸试验',style='Caption')
        d.add_paragraph('表 1  模拟测量值',style='Caption')
        tb=d.add_table(rows=3,cols=3);tb.style='Table Grid'
        for y,xs in enumerate([['工况','温度 / K','系数'],['A','350','0.500'],['B','360','−0.031']]):
            for x,v in enumerate(xs):
                tb.cell(y,x).text=v
                tb.cell(y,x).paragraphs[0].paragraph_format.first_line_indent=Pt(0)
        if not tmpl:
            for k in range(large):
                d.add_heading(f'合成试验 {k+1}',2)
                for i in range(7):d.add_paragraph(f'第 {i+1} 组数据，保持绝对温度为 350 K，观测均值为 0.500。'*4)
        d.add_heading('参考文献',1)
        for k in range(1,3):
            d.add_paragraph((f'[{k}] 著录规范示例 {k}。' if tmpl else f'{k}. Test Author. Synthetic sample {k} [J]. Demo, 2025.'),style='bibliography')
        d.core_properties.author='';d.core_properties.last_modified_by=''
        dest=root/('示例模板.docx' if tmpl else '合成论文.docx')
        with dest.open('xb') as f:d.save(f)
        files.append(dest)
    return files

if __name__=='__main__':example(sys.argv[1])
