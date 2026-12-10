"""Two-page visual sponsor handout, using source-derived chart artifacts."""
import argparse
import json
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor,white
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle


def build(source,output):
    """Build the two-page visual sponsor meeting handout PDF."""
    if output.exists():raise ValueError('Use a fresh PDF output path')
    data=json.loads((source/'brief_data.json').read_text());root=Path(__file__).resolve().parents[1]
    fonts=next((root/'.venv/lib').glob('python*/site-packages/matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf')).parent
    # Use matplotlib's bundled DejaVuSans TTFs on the 792x612 pt landscape US Letter canvas.
    for face,file in [('BriefSans','DejaVuSans.ttf'),('BriefBold','DejaVuSans-Bold.ttf')]:pdfmetrics.registerFont(TTFont(face,str(fonts/file)))
    pdfmetrics.registerFontFamily('BriefSans',normal='BriefSans',bold='BriefBold')
    output.parent.mkdir(parents=True,exist_ok=True)
    c=canvas.Canvas(str(output),pagesize=(792,612));c.setTitle('Space Launch Study - Sponsor Progress Brief');c.setAuthor('Capstone Project')
    ink=HexColor('#213e50');muted=HexColor('#57707f');teal=HexColor('#008979')
    def text(value,x,y,width,size=10,leading=None,bold=False,color=ink):
        """Wrap and draw a styled paragraph at (x, y) and return its rendered height."""
        # ReportLab Paragraph draws upward from the baseline; offset by h to anchor top-left at y.
        style=ParagraphStyle('brief',fontName='BriefBold' if bold else 'BriefSans',fontSize=size,leading=leading or size*1.35,textColor=color)
        p=Paragraph(value,style);w,h=p.wrap(width,1000);p.drawOn(c,x,y-h);return h
    def header(kicker,title,subtitle,page):
        """Draw the page header banner, subtitle, and source footer."""
        c.setFillColor(teal);c.setFont('BriefBold',8);c.drawString(34,582,kicker)
        text(title,34,569,724,size=23,bold=True)
        text(subtitle,34,531,724,size=10,color=muted)
        c.setStrokeColor(HexColor('#d5e1e7'));c.line(34,45,758,45)
        text('Sources [1] Coastal study, 17 Nov 2026  |  [2] Two-flight case audit, 17 Nov 2026',34,35,690,size=7.2,color=muted)
        c.setFillColor(muted);c.setFont('BriefSans',8);c.drawRightString(758,25,str(page))
    def chart(title,file,x,y,width=350,height=230):
        """Draw a titled chart image within the specified bounding box."""
        text(title,x,y+height+22,width,size=12,bold=True)
        c.drawImage(str(source/file),x,y,width=width,height=height,preserveAspectRatio=True,anchor='c',mask='auto')
    def question(label,value,x,y,width,height=79):
        """Draw a rounded callout box containing a sponsor discussion prompt."""
        c.setFillColor(HexColor('#edf5f5'));c.roundRect(x,y,width,height,7,stroke=0,fill=1)
        text(label,x+12,y+height-10,width-24,size=8.5,bold=True,color=teal)
        text(value,x+12,y+height-28,width-24,size=10)

    header('SPONSOR MEETING  /  17 NOVEMBER 2026','Space launch study: progress & coverage','West Coast / Vandenberg  |  July 2026 pilot  |  Collection, cleaning and analysis software implemented',1)
    metrics=[(str(data['launch_days']),'July launch days'),(str(data['component_blocks']),'Published time blocks'),(str(data['pilot_journeys']),'Focused pilot journeys'),(str(data['passing_tests']),'Tests passed: latest run')]
    for i,(number,label) in enumerate(metrics):
        x=34+i*184;c.setFillColor(HexColor('#f1f5f7'));c.roundRect(x,466,172,47,5,stroke=0,fill=1)
        text(number,x+10,505,45,size=20,bold=True);text(label,x+57,496,105,size=8.7)
    chart('1  How much of the shared segment is measurable?','01_segment_coverage.png',34,209,height=224)
    chart('2  Observed paths and published launch areas','02_case_routes.png',408,209,height=224)
    text('Only 4/16 journeys reach the primary gate with usable tracks. No target has three compatible control dates. [1]',34,198,350,size=9.5)
    text('Two paths overlap published Area A. Crosses mark rejected points. Partial routes; actual activation/release remain unknown. [2]',408,198,350,size=9.5)
    question('ASK 1  /  COMPARABLE SEGMENTS','Which shared coastal segment and endpoint tolerance would you accept for comparison?',34,64,350,83)
    question('ASK 2  /  MISSING TRACKS','Can you help obtain continuous coastal/oceanic tracks for target and control dates?',408,64,350,83)
    c.showPage()

    header('CASE EVIDENCE  /  TWO FLIGHTS','Timing and source quality','These diagnostic cases do not yet establish launch-caused rerouting or distance changes.',2)
    chart('3  Published times versus observed overlaps','03_distinct_time_bases.png',34,261,height=230)
    chart('4  United: discrepancy around a rejected jump','04_position_discrepancy.png',408,261,height=230)
    text('Overlap links follow the 01:32 UTC FAA launch report. Published validity and actual release are different time bases. Primary attempt shown. [2]',34,244,350,size=9.5)
    text('Original positions differ from interpolated ADS-B positions by 3.41 km and 0.28 km. No automatic repair is supported; Delta coverage remains missing. [2]',408,244,350,size=9.5)
    question('ASK 3  /  ACTUAL OPERATIONS','Who can provide Area A activation/release and amendment records for July 14, 02:11-02:16 UTC?',34,85,234,100)
    question('ASK 4  /  SOURCE QUALITY','What do the IFF status/source handoff codes mean? Is another position source available?',279,85,234,100)
    question('ASK 5  /  NEXT PRIORITY','Should we prioritize reliable comparison tracks or more launch dates before future scenarios?',524,85,234,100)
    text('ADSB.lol trace-derived data: ODbL-1.0. Position interpolation is a diagnostic comparison, not ground truth.',34,65,724,size=7.5,color=muted)
    c.linkURL('https://www.adsb.lol/docs/open-data/historical',(34,51,435,66),relative=0,thickness=0)
    c.save()
    print(str(output.resolve()))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();build(a.source,a.out)
