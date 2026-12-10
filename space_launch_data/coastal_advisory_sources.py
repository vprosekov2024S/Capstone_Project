"""Capture public ATCSCC day indexes and bounded operation-context records."""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import urljoin

from collect import HTTP
from memo_common import fresh_output,identity,write_json


class Links(HTMLParser):
    """Parse five-column ATCSCC advisory index table rows and anchor URLs."""
    def __init__(self):
        """Initialize HTML table row and advisory link state."""
        super().__init__();self.links=[];self.cells=None;self.cell=None;self.url=None
    def handle_starttag(self,tag,attrs):
        """Track table rows, cells, anchor hrefs, and line breaks."""
        if tag=='tr':self.cells=[];self.url=None
        if tag=='td' and self.cells is not None:self.cell=[]
        if tag=='a' and self.cells is not None:self.url=dict(attrs).get('href','')
        if tag=='br' and self.cell is not None:self.cell.append(' ')
    def handle_data(self,data):
        """Accumulate text inside an active table cell."""
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        """Finalize table cells and store five-column advisory link entries."""
        if tag=='td' and self.cell is not None:
            self.cells.append(' '.join(''.join(self.cell).split()));self.cell=None
        if tag=='tr' and self.cells is not None:
            if self.url and len(self.cells)==5:
                self.links.append(dict(url=self.url,text=self.cells[3],control_element=self.cells[1],
                    advisory_number=self.cells[0],sent_time=self.cells[4]))
            self.cells=None


def run(args):
    """Fetch public ATCSCC day indexes and capture selected operational advisories."""
    out=fresh_output(args.out);http=HTTP(out/'raw',timeout_seconds=45,attempts=2);index=[]
    days=['2026-07-06','2026-07-07','2026-07-13','2026-07-14','2026-07-20','2026-07-21','2026-07-27','2026-07-28']
    for day in days:
        params=dict(whichAdvisories='ATCSCC',advisoryCategory='All',date=day,airflow='true',ctop='true',gStop='true',gDelay='true',route='true',other='true')
        p=http.fetch(day+'/index.html','https://www.fly.faa.gov/adv/adv_list',params)
        parser=Links();parser.feed(p.read_text(errors='replace'))
        for r in parser.links:
            if re.search(r'adv_(?:otherdis|spt|gdp|gstop)|adv_oisedit_dis',r['url'],re.I):
                issued=datetime.strptime(r['sent_time'],'%m/%d/%y %H:%M').replace(tzinfo=timezone.utc)
                index.append(dict(day=day,title=r['text'],control_element=r['control_element'],
                    advisory_number=r['advisory_number'],issued_utc=issued.isoformat(),url=urljoin('https://www.fly.faa.gov',r['url'])))
        print(day+': indexed',flush=True)
    write_json(out/'index_records.json',index);write_json(out/'index_manifest.json',http.records)
    current={'2026-07-07','2026-07-14','2026-07-21','2026-07-28'}
    selected=[]
    for r in index:
        context=r['title']+' '+r['control_element'];hour=datetime.fromisoformat(r['issued_utc']).hour
        relevant_time=hour<=12 if r['day'] in current else hour>=18
        if re.search(r'\bLAX\b|\bHNL\b|HONOLULU',context,re.I) or (relevant_time and re.search(r'OPERATIONS PLAN|ZLA|ZOA|ZAK|PACIFIC|HAWAII|ROUTE|REROUTE|ALTRV',context,re.I)):
            selected.append(r)
    # Preserve the complete indexes. This bounded title screen is not a complete
    # advisory/weather search and never proves absence of disruptions.
    unique={r['url']:r for r in selected};records=[]
    def fetch(item):
        """Download a single ATCSCC advisory HTML page and record its status."""
        number,item=item;h=HTTP(out/'raw',timeout_seconds=40,attempts=2)
        try:
            path=h.fetch(f"captures/{number:03d}.html",item['url'])
            return dict(**item,status='retrieved',**h.records[-1],identity=identity(path))
        except Exception as e:return dict(**item,status='unavailable',error=f'{type(e).__name__}: {str(e)[:180]}')
    with ThreadPoolExecutor(max_workers=3) as pool:
        for job in as_completed([pool.submit(fetch,item) for item in enumerate(unique.values(),1)]):records.append(job.result())
    write_json(out/'source_manifest.json',dict(records=records,index_manifest=http.records,implementation=identity(Path(__file__)),
        selection='All eight complete indexes retained. Capture all direct LAX/HNL titles; operations plans/region/routes/ALTRV issued >=18UTC previous date or <=12:59UTC study date. Incomplete applicability/revision search.',
        no_notam_archive_access_attempted=True))
    print(f'{len(index)} index entries; {len(records)} captures',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);run(p.parse_args())
