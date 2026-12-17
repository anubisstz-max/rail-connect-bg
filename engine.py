import re,json,time,threading,urllib.request,os,math
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit
TZ=ZoneInfo('Europe/Sofia'); BASE='https://live.bdz.bg/bg/'
STATIONS='София|София Север|Искър|Мездра|Червен бряг|Левски|Горна Оряховица|Русе|Каспичан|Варна|Карнобат|Бургас|Дъбово|Тулово|Стара Загора|Пловдив|Септември|Карлово|Перник|Дупница|Бойчиновци|Брусарци|Самуил|Синдел|Волуяк|Зимница|Димитровград|Нова Загора|Подуяне Пътническа|Радомир|Съединение|Долно Езерово|Комунари|Ветово|Царева ливада|Дряново|Ямбол|Крумово|Белозем'.split('|')
REGISTRY={'София':'sofia','Мездра':'mezdra','Горна Оряховица':'gorna-orjahovica'}
class Text(HTMLParser):
 def __init__(self): super().__init__(); self.parts=[]; self.skip=0
 def handle_starttag(self,t,a):
  if t in ('script','style'): self.skip+=1
  if t in ('div','p','li','tr','td','h1','h2','br','section','span','s','del'): self.parts.append(' ')
 def handle_endtag(self,t):
  if t in ('script','style'): self.skip=max(0,self.skip-1)
  if t in ('div','p','li','tr','td','h1','h2','section','span','s','del'): self.parts.append(' ')
 def handle_data(self,d):
  if not self.skip: self.parts.append(d)
def near(hm,now):
 h,m=map(int,hm.split(':')); d=now.replace(hour=h,minute=m,second=0,microsecond=0); return min([d-timedelta(days=1),d,d+timedelta(days=1)],key=lambda x:abs(x-now))
def parse(html,station,now,kind):
 p=Text();p.feed(html); text=' '.join(''.join(p.parts).split()); stamp=re.search(r'Данни към\s*(\d{2}:\d{2})',text)
 if not stamp or station not in text or ('Пристигащи' if kind=='arrivals' else 'Заминаващи') not in text: raise ValueError('Неразпознато табло')
 source=near(stamp[1],now)
 if abs((now-source).total_seconds())>300: raise ValueError('Остарели данни')
 text=text.split('Информацията за движението')[0]
 pattern=r'(?<!\d)(\d{2}:\d{2})\s*(?:(\d{2}:\d{2})\s*)?(?:(\d{1,2}/\d{1,2})\s*)?([^\d]{1,100}?)\s*((?:МБВ|КПВ|БВ|ПВ|ЕВ|EV|МВ)\s*\d+)'
 matches=list(re.finditer(pattern,text)); rows=[]
 for i,m in enumerate(matches):
  tail=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)]
  if re.search('отмен|анули|не се движ',tail,re.I): continue
  delay=re.search(r'Закъснение\s*(\d+)\s*мин',tail,re.I); minutes=int(delay[1]) if delay else 0
  planned=near(m[1],source)
  if m[3]:
   day,month=map(int,m[3].split('/')); candidates=[planned.replace(year=y,month=month,day=day) for y in (source.year-1,source.year,source.year+1)]; planned=min(candidates,key=lambda x:abs(x-source))
  expected=planned+timedelta(minutes=minutes)
  if bool(m[2])!=bool(delay) or (m[2] and expected.strftime('%H:%M')!=m[2]): raise ValueError('Несъответствие на час и закъснение')
  track=re.search(r'Коловоз\s+([\w]+)',tail); train=' '.join(m[5].split()); rows.append(dict(train=train,direction=m[4].strip(),planned=planned.isoformat(),expected=expected.isoformat(),delay=minutes,track=track[1] if track else None,carrier='Ивкони Експрес (по код ЕВ)' if train.startswith(('ЕВ','EV')) else 'Непотвърден превозвач'))
 if not rows: raise ValueError('Няма разпознати влакове')
 return rows,source
def connections(a,b,now,minimum=5):
 result=[]
 for x in a:
  for y in b:
   if x['train'].split()[-1]==y['train'].split()[-1] or x['direction']==y['direction']: continue
   ap,dp,ae,de=[datetime.fromisoformat(v) for v in (x['planned'],y['planned'],x['expected'],y['expected'])]; gap=(dp-ap).total_seconds()/60
   if not minimum<=gap<=120 or de<now: continue
   wait=max(0,math.ceil((ae+timedelta(minutes=minimum)-de).total_seconds()/60)); result.append(dict(incoming=x,outgoing=y,wait=wait,kind='Възможна, непотвърдена'))
 return sorted(result,key=lambda r:-r['wait'])
state={s:dict(error='Извън тестовия обхват' if s not in REGISTRY else 'Автоматичното извличане е изключено',connections=[]) for s in STATIONS}; lock=threading.Lock()
def scan():
 while True:
  for s,slug in REGISTRY.items():
   url=''
   try:
    rows=[]; stamps=[]
    for kind in ('arrivals','departures'):
     url=BASE+slug+'/'+kind
     with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'RailConnectBG/0.4 (pilot)'}),timeout=15) as f: html=f.read().decode('utf-8')
     r,stamp=parse(html,s,datetime.now(TZ),kind); rows.append(r); stamps.append(stamp);time.sleep(5)
    value=dict(updated=min(stamps).isoformat(),connections=connections(*rows,datetime.now(TZ)),error=None,arrivals=rows[0],departures=rows[1])
   except Exception as e: value=dict(error=str(e),url=url,connections=[])
   with lock: state[s]=value
   time.sleep(5)
  time.sleep(180)
class Handler(SimpleHTTPRequestHandler):
 def do_GET(self):
  self.path=urlsplit(self.path).path
  if self.path=='/health':
   self.send_response(200);self.end_headers();self.wfile.write(b'OK');return
  if self.path=='/api/status':
   with lock: data=json.dumps(state,ensure_ascii=False).encode()
   self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
  elif self.path in ('/','/index.html','/manual.html'): super().do_GET()
  else: self.send_error(404)
if __name__=='__main__':
 os.chdir(Path(__file__).parent)
 if os.getenv('ENABLE_LIVE')=='1': threading.Thread(target=scan,daemon=True).start()
 ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8765'))),Handler).serve_forever()
