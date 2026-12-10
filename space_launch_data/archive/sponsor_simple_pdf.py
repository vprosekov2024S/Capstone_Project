"""Plain-language sponsor handout. Uses unchanged source-derived measurements."""
import argparse
import json
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle


def build(source,output):
    """Build the two-page plain-language sponsor update PDF."""
    if output.exists():raise ValueError('Use a fresh PDF output path')
    data=json.loads((source/'brief_data.json').read_text());root=Path(__file__).resolve().parents[1]
    fonts=next((root/'.venv/lib').glob('python*/site-packages/matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf')).parent
    # Register matplotlib's bundled DejaVuSans TTFs on a 792x612 pt landscape Letter canvas.
    for name,file in [('Simple','DejaVuSans.ttf'),('SimpleBold','DejaVuSans-Bold.ttf')]:pdfmetrics.registerFont(TTFont(name,str(fonts/file)))
    pdfmetrics.registerFontFamily('Simple',normal='Simple',bold='SimpleBold')
    output.parent.mkdir(parents=True,exist_ok=True);c=canvas.Canvas(str(output),pagesize=(792,612))
    c.setTitle('Space Launch Study - Simple Sponsor Update');c.setAuthor('Capstone Project')
    ink=HexColor('#213e50');teal=HexColor('#008979');muted=HexColor('#58717f')
    def text(value,x,y,width,size=12,bold=False,color=ink):
        """Wrap and draw a styled paragraph at (x, y)."""
        # Offset drawing origin by rendered paragraph height so y marks the top edge.
        p=Paragraph(value,ParagraphStyle('simple',fontName='SimpleBold' if bold else 'Simple',fontSize=size,leading=size*1.35,textColor=color))
        _,height=p.wrap(width,1000);p.drawOn(c,x,y-height)
    def header(title,page):
        """Draw the page header banner, divider line, and source footer."""
        text('SPONSOR UPDATE | NOVEMBER 17, 2026',36,582,720,9,bold=True,color=teal)
        text(title,36,560,720,25,bold=True)
        c.setStrokeColor(HexColor('#d8e4e9'));c.line(36,42,756,42)
        text('July 2026 study | Sources: coastal review and two-flight case review, November 17, 2026',36,32,690,7.5,color=muted)
        c.setFont('Simple',8);c.setFillColor(muted);c.drawRightString(756,22,str(page))
    def question(label,value,x,y,width,height=81):
        """Draw a rounded callout box with a sponsor question."""
        c.setFillColor(HexColor('#edf5f5'));c.roundRect(x,y,width,height,7,stroke=0,fill=1)
        text(label,x+13,y+height-10,width-26,9,bold=True,color=teal)
        text(value,x+13,y+height-28,width-26,12)
    header('Space launches and airline routes',1)
    text('The code collects data, checks flight paths and makes maps.',36,518,720,14)
    metrics=[(str(data['launch_days']),'launch days mapped'),(str(data['pilot_journeys']),'flights in our closer look'),('3','other Mondays to compare')]
    for i,(number,label) in enumerate(metrics):
        x=36+244*i;c.setFillColor(HexColor('#f1f5f7'));c.roundRect(x,444,232,49,5,stroke=0,fill=1)
        text(number,x+12,482,45,22,bold=True);text(label,x+59,475,164,10.5)
    text('1. We need more complete flight paths',36,425,350,12,bold=True)
    text('2. Two example flight paths',406,425,350,12,bold=True)
    c.drawImage(str(source/'01_segment_coverage.png'),36,205,width=350,height=204,preserveAspectRatio=True,anchor='c')
    c.drawImage(str(source/'02_case_routes.png'),406,205,width=350,height=204,preserveAspectRatio=True,anchor='c')
    text('Only 4 of 16 flights have enough usable data to measure our main coastal section.',36,187,350,11)
    text('The paths cross a published launch area. We do not know if the restriction was still active.',406,187,350,11)
    question('ASK YOUR SPONSOR','Can you help us get more complete flight tracking data?',36,60,350)
    question('ASK YOUR SPONSOR','Is this section of the route a useful starting point?',406,60,350)
    c.showPage()
    header('The key missing piece: reopening times',2)
    text('We cannot yet say the launch made flights longer or shorter.',36,518,720,14,bold=True)
    text('3. When did the flights cross the published area?',36,478,720,13,bold=True)
    c.drawImage(str(source/'03_distinct_time_bases.png'),132,235,width=528,height=218,preserveAspectRatio=True,anchor='c')
    text('The crossings were about 40 minutes after the FAA said the rocket had launched.<br/>The pink bars show published restriction times, not confirmed closing or reopening times.',60,211,672,12)
    question('ASK YOUR SPONSOR','Who can tell us when these launch areas actually reopened?',36,61,350,93)
    question('ASK YOUR SPONSOR','What should we focus on next: better flight data or more launch dates?',406,61,350,93)
    c.save();print(str(output.resolve()))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();build(a.source,a.out)
