"""Run only with permission from source provider; checks candidate boards sequentially."""
import argparse, urllib.request, time, json
from engine import CANDIDATES, BASE, parse, TZ, datetime
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--authorized',action='store_true');a=p.parse_args()
 if not a.authorized:p.error('Source permission required')
 report={}
 for station,slug in CANDIDATES.items():
  report[station]={}
  for kind in ('arrivals','departures'):
   url=BASE+slug+'/'+kind
   try:
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'RailConnectBG/0.7 verification'}),timeout=15) as f: rows,stamp=parse(f.read().decode('utf-8'),station,datetime.now(TZ),kind)
    report[station][kind]={'url':url,'parsed':len(rows),'source':stamp.isoformat()}
   except Exception as e:report[station][kind]={'url':url,'error':str(e)}
   time.sleep(10)
  print(station,report[station],flush=True)
  with open('station-report.json','w') as f:json.dump(report,f,ensure_ascii=False,indent=2)
