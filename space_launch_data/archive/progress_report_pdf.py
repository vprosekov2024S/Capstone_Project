"""Render a compact progress PDF from the dated progress-review JSON artifact.

Run with the bundled PDF Python runtime (reportlab/pypdf); scientific data
preparation remains in the project's .venv via pipeline.py progress-review.
"""
import argparse
import json
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak,Image,KeepTogether
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont


def build(source,output):
    """Build the multi-page progress review PDF from JSON and map artifacts."""
    if output.exists():raise ValueError('Use a fresh PDF output path')
    d=json.loads((source/'progress.json').read_text())
    output.parent.mkdir(parents=True,exist_ok=True)
    root=Path(__file__).resolve().parents[1]
    fonts=next((root/'.venv/lib').glob('python*/site-packages/matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf')).parent
    # Reuse matplotlib's bundled DejaVuSans TTFs so PDF rendering does not depend on system fonts.
    for face,file in [('ReportSans','DejaVuSans.ttf'),('ReportSans-Bold','DejaVuSans-Bold.ttf'),('ReportSans-Oblique','DejaVuSans-Oblique.ttf'),('ReportSans-BoldOblique','DejaVuSans-BoldOblique.ttf')]:
        pdfmetrics.registerFont(TTFont(face,str(fonts/file)))
    pdfmetrics.registerFontFamily('ReportSans',normal='ReportSans',bold='ReportSans-Bold',italic='ReportSans-Oblique',boldItalic='ReportSans-BoldOblique')
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name='Body',fontName='ReportSans',fontSize=10,leading=14,spaceAfter=8,textColor=colors.HexColor('#25414e')))
    styles.add(ParagraphStyle(name='SmallText',parent=styles['Body'],fontSize=8.2,leading=11,spaceAfter=5))
    styles['Title'].fontName='ReportSans-Bold';styles['Title'].textColor=colors.HexColor('#14556a')
    for name in ['Heading1','Heading2']:
        styles[name].fontName='ReportSans-Bold'
        styles[name].textColor=colors.HexColor('#14556a');styles[name].spaceAfter=10
    p=lambda text,style='Body':Paragraph(text,styles[style])
    story=[]
    def add(text,style='Body'):
        """Append a styled Paragraph block to the report story."""
        story.append(p(text,style))
    def table(headers,rows,widths,small=True):
        """Append a styled ReportLab table and trailing spacer to the story."""
        # Escape raw strings before passing into ReportLab Paragraph XML markup.
        data=[[p(escape(str(x)),'SmallText' if small else 'Body') for x in row] for row in [headers,*rows]]
        t=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e0eef2')),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7),('LINEBELOW',(0,0),(-1,-1),.3,colors.HexColor('#c8d6da'))]))
        story.append(t);story.append(Spacer(1,10))
    add('SPACE LAUNCH IMPACTS','Title')
    add('Project progress and memo alignment','Heading1')
    add('November 16, 2026 | West Coast / Vandenberg | July 2026 pilot','SmallText')
    add('<b>The project follows the selected memo methods, but verified impact research is not complete.</b> Collection, cleaning, comparison software, maps and diagnostics are implemented. Current numerical comparisons use published restriction windows; they do not establish causal launch effects.')
    add('What is implemented and what is established','Heading2')
    table(['Area','Current position'],[
        ['Data pipeline','124,484 public flight records; 7,417 weather observations; 6,350 candidate scopes across 104 routes; 1,424 draft flight/window rows. These are different populations.'],
        ['Published restrictions','Eight Pacific launch days and 42 component/time blocks recovered. Actual enforcement, complete amendments and release times remain unverified.'],
        ['Descriptive routing','28 route/window comparisons across 20 routes; 39 target and 128 comparison journeys. Geographic selection and missing coverage remain limitations.'],
        ['Scientific readiness','Integrated audit: 49 groups / 172 pairs. No group has three controls passing all available evidence screens. No verified launch effect or forecast.'],
        ['Software checks','179 active tests passed on this report run, including five new presentation/missingness/boundary checks. Test success does not approve scientific evidence.'],
        ['Collaboration','Code is in a private GitHub repository. Codex team-PR reviews on PR open are enabled; the first on-demand setup review completed. Outputs and data remain local.'],
    ],[112,392])
    add('What you can say about progress','Heading2')
    add('"We have a working data pipeline and exploratory routing results. We recovered the published restriction footprints, identified circling and comparison problems, and now separate airport-area routing consistently. We are still validating comparable flights and restriction timing before attributing effects or forecasting future impacts."')
    story.append(PageBreak())
    add('1. Are we following all the technical memos?','Heading1')
    add('Yes in purpose, structure and selected methods. TM1 defines the research question; revised TM2 defines five components; TM3 chooses launch-period analysis and scenario-based simulation. Alternative methods discussed in the memos are choices that were evaluated, not all required implementations.')
    table(['Requirement / component','Status','Work remaining'],[
        [r['component'],r['status'],r['remaining']] for r in d['requirements']
    ],[131,135,238])
    add('Important differences from a finished memo deliverable','Heading2')
    add('<b>Duration:</b> TM3 targets approximately six months, conditional on usable coverage. The current July pilot is narrower. <b>Control support:</b> many candidate dates exist, but three scientifically supported control windows per retained event stratum have not been established. <b>Outcomes:</b> potentially affected traffic and extra distance remain primary; time, fuel and cost need additional evidence.')
    add('Memo versions checked','Heading2')
    add('TM1: main.tex in tech_memo_1_overleaf_project.zip (September 8). Revised TM2: main.tex in Tech_Memo_2_Overleaf_Project.zip (September 17). TM3: Tech_Memo_3_Overleaf_Project.pdf (October 1), checked against main.tex in Tech_Memo_3_Alan_Revision.zip. Selected methods agree. Separate assignment specifications, ethics deliverables and bibliography claims were not audited.','SmallText')
    story.append(PageBreak())
    add('2. Fixing the airport-circling comparison','Heading1')
    add('The consistent-segment sensitivity applies the same rule to target and comparison flights: first exit from 75 km around departure to first entry into 150 km around arrival. It preserves observed paths and every turn inside the measured segment. These radii are exploratory measurement boundaries, not restriction zones.')
    story.append(Image(str(source/'airport_scope_map.png'),width=441,height=333))
    add('What changed in the progress output','Heading2')
    add('<b>All 39 targets remain:</b> 15 pass the available endpoint screen; 23 require endpoint review; 1 lacks a usable fixed comparison. The report withholds displayed segment differences for the latter 24. Passing the screen remains exploratory, not scientific approval.')
    add(f"Five detected circling intervals lie entirely outside the default segment and two partly overlap it. The same detector finds <b>{d['remaining_default_segment_circle_candidates']} qualifying closed-turn candidates in {d['measured_default_scopes']} measurable default segments</b>. This does not prove all vectoring is removed, identify ATC holding, or establish a turn's cause.")
    add('<b>SKW6330 example:</b> the original -118.6 km difference and -11.9 km segment sensitivity are not verified launch savings. The segment fails the 10 km endpoint screen, so it is withheld as a comparison result in the new dashboard. The excluded distance includes more than circling.','SmallText')
    story.append(PageBreak())
    add('3. Remaining work and review checklist','Heading1')
    table(['Next task','Acceptance evidence'],[
        ['Explain the seven circling intervals','Flight-specific ATC evidence where available, applicable traffic programs, runway context and en-route weather. Keep unknown causes unknown.'],
        ['Resolve measurement scope','Independently justified entry/exit locations and comparable crossings, continuous QC-passing observations, all original controls retained or an explicit unavailable result.'],
        ['Study a plausible interaction corridor','LAX-HNL around July 13 is selected by baseline interaction and three candidate control dates, not by its distance sign. Audit common-segment feasibility and national route population; never bridge oceanic gaps.'],
        ['Validate historical estimates','Actual component activation/release and amendment history, external-factor review, physical identity, common supported controls, placebo checks and whole-window uncertainty.'],
        ['Build future scenarios','Eligible historical events, sourced Vandenberg counts and separate traffic assumptions. Report low/expected/high ranges and holdout limitations; no invented validation accuracy.'],
    ],[142,362])
    add('4. Reproduce and inspect','Heading1')
    add('Run the active pipeline follow-up from the project root:','SmallText')
    add('.venv/bin/python space_launch_data/pipeline.py progress-review<br/>--out impact_modeling/progress_next_run','SmallText')
    add('The HTML companion includes all 39 target records, a flight/status filter, seven episode intervals, raw sensitivity fields, comparison decisions and source hashes. Files: flight_comparison_review.csv, airport_circling_audit.csv, progress.json and provenance.json.','SmallText')
    add('Evidence used for this progress review','Heading2')
    add('Local source reports:<br/>[1] impact_modeling/pipeline_july_2026_complete_2026-11-05/summary.json<br/>[2] impact_modeling/launch_effects_review_2026-11-10/summary.json<br/>[3] impact_modeling/circling_review_2026-11-11/summary.json and its comparison, episode, scope and observed-point files.<br/>[4] Memo sources listed on page 2; exact archive/PDF identities are in provenance.json.<br/>[5] Current active-suite output: test_results.txt in the HTML report folder.','SmallText')
    add('The report reuses existing evidence; it does not claim a fresh data acquisition, original FAA authentication, complete affected-flight coverage or a verified forecast. Earlier dated outputs and source tracks remain intact.','SmallText')
    def footer(canvas,doc):
        """Draw the page footer rule, label, and page number."""
        canvas.setStrokeColor(colors.HexColor('#c8d6da'));canvas.line(54,42,558,42)
        canvas.setFont('ReportSans',8);canvas.setFillColor(colors.HexColor('#526b78'))
        canvas.drawString(54,29,'CNA capstone | Progress review | November 16, 2026')
        canvas.drawRightString(558,29,str(doc.page))
    SimpleDocTemplate(str(output),pagesize=letter,rightMargin=54,leftMargin=54,topMargin=45,bottomMargin=55,title='Space Launch Impacts - Progress Review',author='Capstone Project').build(story,onFirstPage=footer,onLaterPages=footer)


if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--source',type=Path,required=True);a.add_argument('--out',type=Path,required=True);x=a.parse_args();build(x.source,x.out)
