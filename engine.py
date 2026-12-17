import re, json, time, threading, urllib.request, unicodedata, os, math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
TZ=ZoneInfo('Europe/Sofia'); BASE='https://live.bdz.bg/bg/'
STATIONS='София|София Север|Искър|Мездра|Червен бряг|Левски|Горна Оряховица|Русе|Каспичан|Варна|Карнобат|Бургас|Дъбово|Тулово|Стара Загора|Пловдив|Септември|Карлово|Перник|Дупница|Бойчиновци|Брусарци|Самуил|Синдел|Волуяк|Зимница|Димитровград|Нова Загора|Подуяне Пътническа|Радомир|Съединение|Долно Езерово|Комунари|Ветово|Царева ливада|Дряново|Ямбол|Крумово|Белозем'.split('|')
TRANS=dict(zip('абвгдежзийклмнопрстуфхцчшщъьюя',['a','b','v','g','d','e','zh','z','i','y','k','l','m','n','o','p','r','s','t','u','f','h','c','ch','sh','sht','a','y','yu','ya']))
def slug(s): return {'Подуяне Пътническа':'podujane-passenger','Съединение':'saedinenie'}.get(s,''.join(TRANS.get(c,c) for c in s.lower()).replace(' ','-'))
class Text(HTMLParser):
 def __init__(self): super().__init__(); self.parts=[]; self.skip=0
 def handle_starttag(self,t,a):
  if t in ('script','style'): self.skip+=1
  if t in ('div','p','li','tr','td','h1','h2','br','section'): self.parts.append('\n')
 def handle_endtag(self,t):
  if t in ('script','style'): self.skip=max(0,self.skip-1)
  if t in ('div','p','li','tr','td','h1','h2','section'): self.parts.append('\n')
 def handle_data(self,d):
  if not self.skip: self.parts.append(d)
def parse(html,station,now):
 p=Text();p.feed(html); text=' '.join(''.join(p.parts).split()); stamp=re.search(r'Данни към\s*(\d{2}:\d{2})',text)
 if not stamp or station not in text: raise ValueError('Неразпознато табло')
 source=near(stamp[1],now)
 if abs((now-source).total_seconds())>300: raise ValueError('Остарели данни')
 text=text.split('Информацията за движението')[0]; pattern=r'(?<!\d)(\d{2}:\d{2})\s*(?:(\d{2}:\d{2})\s*)?([^\d]{1,100}?)\s*((?:МБВ|КПВ|БВ|ПВ|ЕВ|EV|МВ)\s*\d+)'
 matches=list(re.finditer(pattern,text)); rows=[]
 for i,m in enumerate(matches):
  tail=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)]
  if re.search('отмен|анули|не се движ',tail,re.I): continue
  delay=re.search(r'Закъснение\s*(\d+)\s*мин',tail,re.I)
  planned=near(m[1],source); expected=planned+timedelta(minutes=int(delay[1])) if delay else planned
  if m[2] and expected.strftime('%H:%M')!=m[2]: continue
  if not m[2] and delay: continue
  rows.append(dict(train=re.sub(r'\s+',' ',m[4]),direction=m[3].strip(),planned=planned.isoformat(),expected=expected.isoformat()))
 if not rows: raise ValueError('Няма разпознати влакове; проверете таблото')
 return rows
def near(hm,now):
 h,m=map(int,hm.split(':')); d=now.replace(hour=h,minute=m,second=0,microsecond=0); return min([d-timedelta(days=1),d,d+timedelta(days=1)],key=lambda x:abs(x-now))
def connections(a,b,now,minimum=5):
 result=[]
 for x in a:
  for y in b:
   if x['train'].split()[-1]==y['train'].split()[-1] or x['direction']==y['direction']: continue
   ap,dp,ae,de=[datetime.fromisoformat(v) for v in (x['planned'],y['planned'],x['expected'],y['expected'])]; gap=(dp-ap).total_seconds()/60
   if not minimum<=gap<=120 or de<now: continue
   wait=max(0,math.ceil((ae+timedelta(minutes=minimum)-de).total_seconds()/60)); result.append(dict(incoming=x,outgoing=y,wait=wait,kind='Възможна, непотвърдена'))
 return sorted(result,key=lambda r:-r['wait'])
state={s:dict(error="Очаква първа проверка",connections=[]) for s in STATIONS}; lock=threading.Lock()
def scan():
 while True:
   for s in ('София','Мездра','Горна Оряховица'):
   try:
    rows=[]
    for kind in ('arrivals','departures'):
     url=BASE+slug(s)+'/'+kind
     with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'RailConnectBG/0.2 (prototype)'}),timeout=15) as f: html=f.read().decode('utf-8')
     rows.append(parse(html,s,datetime.now(TZ)));time.sleep(5)
    value=dict(updated=datetime.now(TZ).isoformat(),connections=connections(*rows,datetime.now(TZ)),error=None)
   except Exception as e: value=dict(error=str(e),connections=[])
   with lock: state[s]=value
  time.sleep(180)
class Handler(SimpleHTTPRequestHandler):
 def do_GET(self):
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
 else:
  for s in state: state[s]['error']='Автоматичното извличане е изключено до проверка на източника'
 ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8765'))),Handler).serve_forever()
