"""Graph, title, one-line description and question. No decorative layout."""
import argparse
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle


def build(source,output):
    """Build a minimal four-page PDF pairing chart PNGs with plain-language questions."""
    if output.exists():raise ValueError('Use a fresh PDF output path')
    root=Path(__file__).resolve().parents[1]
    fonts=next((root/'.venv/lib').glob('python*/site-packages/matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf')).parent
    # Register matplotlib's DejaVuSans TTFs for deterministic local PDF font embedding.
    for name,file in [('Plain','DejaVuSans.ttf'),('PlainBold','DejaVuSans-Bold.ttf')]:pdfmetrics.registerFont(TTFont(name,str(fonts/file)))
    pages=[
        ('Flight data passing our checks','01_segment_coverage.png',
         'Gray means the full section does not pass our current data checks.<br/>'
         'For the main coastal section, we stop at a position jump in 12 tracks, even though later points exist.<br/>'
         'Those jumps are in the source records. Later points are kept, but not joined across the jump.',
         'Can we get more flight tracking data?'),
        ('Where the coastal sections end','05_coastal_sections_map.png',
         'All three start when the flight first passes 75 km from LAX.<br/>'
         'Short ends at 120W; main ends at 121W; longer ends at 122W.<br/>'
         'These lines are study cutoffs, not restriction boundaries.',
         'Do these coastal sections make sense for the study?'),
        ('Two flight paths','02_case_routes.png',
         'These recorded paths cross a published launch area. We do not know if the restriction was active.',
         None),
        ('Flight times and launch notice','03_distinct_time_bases.png',
         'The pink bars show published notice times. A cancellation or release record could show an earlier reopening.',
         'Can we get the cancellation or actual reopening records?'),
    ]
    output.parent.mkdir(parents=True,exist_ok=True)
    # 792x612 pt landscape US Letter canvas.
    c=canvas.Canvas(str(output),pagesize=(792,612))
    c.setTitle('Space launch study - graphs and questions')
    c.setSubject('Source: coastal and two-flight case reviews, November 17, 2026. Published-window diagnostics; no causal estimate.')
    def text(value,y,size=12,bold=False):
        """Wrap and draw a left-aligned paragraph at vertical position y."""
        p=Paragraph(value,ParagraphStyle('plain',fontName='PlainBold' if bold else 'Plain',fontSize=size,leading=size*1.4))
        _,height=p.wrap(720,1000);p.drawOn(c,36,y-height)
    for index,(title,image,description,question) in enumerate(pages):
        text(title,575,20,bold=True)
        if index==0:
            c.drawImage(str(source/image),70,236,width=652,height=292,preserveAspectRatio=True,anchor='c')
            text(description,216,12)
        elif index==1:
            c.drawImage(str(source/image),70,188,width=652,height=340,preserveAspectRatio=True,anchor='c')
            text(description,175,12)
        else:
            c.drawImage(str(source/image),70,157,width=652,height=365,preserveAspectRatio=True,anchor='c')
            text(description,128,12)
        if question:text(question,83,13)
        c.showPage()
    c.save();print(output.resolve())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();build(a.source,a.out)
