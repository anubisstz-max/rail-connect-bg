import urllib.error,sqlite3,re,json,time,threading,urllib.request,os,math
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit, quote
TZ=ZoneInfo('Europe/Sofia'); BASE='https://live.bdz.bg/bg/'
STATIONS='София|София Север|Искър|Мездра|Червен бряг|Левски|Горна Оряховица|Русе|Каспичан|Варна|Карнобат|Бургас|Дъбово|Тулово|Стара Загора|Пловдив|Септември|Карлово|Перник|Дупница|Бойчиновци|Брусарци|Самуил|Синдел|Волуяк|Зимница|Димитровград|Нова Загора|Подуяне Пътническа|Радомир|Съединение|Долно Езерово|Комунари|Ветово|Царева ливада|Дряново|Ямбол|Крумово|Белозем'.split('|')
REGISTRY={'София':'sofia','Мездра':'mezdra','Горна Оряховица':'gorna-orjahovica'}
# Only the pilot addresses have evidence from earlier deployment.
PILOT=dict(REGISTRY)
SLUGS='sofia sofia-sever iskar mezdra cherven-brjag levski gorna-orjahovica ruse kaspichan varna karnobat burgas dabovo tulovo stara-zagora plovdiv septemvri karlovo pernik dupnica bojchinovci brusarci samuil sindel volujak zimnica dimitrovgrad nova-zagora podujane-patnicheska radomir saedinenie dolno-ezerovo komunari vetovo careva-livada drjanovo jambol krumovo belozem'.split()
CANDIDATES=dict(zip(STATIONS,SLUGS))
def registry():
 return {s:dict(slug=CANDIDATES[s],verified=s in VERIFIED,active=s in REGISTRY and os.getenv("ENABLE_LIVE")=="1") for s in STATIONS}
# Additional stations require explicit verified mapping, never guessed activation.
extra=json.loads(os.getenv('VERIFIED_STATIONS_JSON','{}'))
if not isinstance(extra,dict) or any(k not in STATIONS or not isinstance(v,str) or not re.fullmatch('[a-z0-9-]+',v) for k,v in extra.items()): raise ValueError('Invalid verified station mapping')
CANDIDATES.update(extra)
# Explicit stage size limits request load; pilot remains default.
STAGE=max(3,min(39,int(os.getenv('STATION_STAGE','3'))))
VERIFIED=dict(PILOT,**extra)
REGISTRY={s:VERIFIED[s] for s in list(PILOT)+[s for s in STATIONS if s in extra and s not in PILOT] if s in VERIFIED}
REGISTRY=dict(list(REGISTRY.items())[:STAGE])
class Text(HTMLParser):
 def __init__(self): super().__init__(); self.parts=[]; self.skip=0
 def handle_starttag(self,t,a):
  if t in ('script','style'): self.skip+=1
  if not self.skip: self.parts.append(' ')
 def handle_endtag(self,t):
  if t in ('script','style'): self.skip=max(0,self.skip-1)
  if not self.skip: self.parts.append(' ')
 def handle_data(self,d):
  if not self.skip: self.parts.append(d)
def near(hm,now):
 h,m=map(int,hm.split(':')); d=now.replace(hour=h,minute=m,second=0,microsecond=0); return min([d-timedelta(days=1),d,d+timedelta(days=1)],key=lambda x:abs(x-now))
def parse(html,station,now,kind,diagnostics=None):
 diagnostics=[] if diagnostics is None else diagnostics
 p=Text();p.feed(html); text=' '.join(''.join(p.parts).split()); stamp=re.search(r'Данни към\s*(\d{2}:\d{2})',text)
 if not stamp or station not in text or ('Пристигащи' if kind=='arrivals' else 'Заминаващи') not in text: raise ValueError('Неразпознато табло')
 source=near(stamp[1],now)
 if abs((now-source).total_seconds())>300: raise ValueError('Остарели данни')
 text=text.split('Информацията за движението')[0]
 pattern=r'(?<!\d)(\d{2}:\d{2})\s*(?:(\d{2}:\d{2})\s*)?(?:(\d{1,2}/\d{1,2})\s*)?([^\d]{1,100}?)\s*((?:МБВ|КПВ|БВ|ПВ|ЕВ|EV|МВ)\s*\d+)'
 matches=list(re.finditer(pattern,text)); rows=[]
 for i,m in enumerate(matches):
  tail=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)]
  train=' '.join(m[5].split())
  delay=None
  try:
   if re.search('отмен|анули|не се движ',tail,re.I): raise ValueError('Отменен влак')
   delay=re.search(r'Закъснение\s*(\d+)\s*мин',tail,re.I)
   if not delay and re.search('закъснение',tail,re.I): raise ValueError('Неразпознато закъснение')
   minutes=int(delay[1]) if delay else 0
   planned=near(m[1],source)
   if m[3]:
    day,month=map(int,m[3].split('/')); candidates=[]
    for y in (source.year-1,source.year,source.year+1):
     try: candidates.append(planned.replace(year=y,month=month,day=day))
     except ValueError: pass
    if not candidates: raise ValueError('Невалидна дата')
    planned=min(candidates,key=lambda x:abs(x-source))
   expected=datetime.fromtimestamp(planned.timestamp()+minutes*60,TZ)
   if m[2] and expected.strftime('%H:%M')!=m[2]: raise ValueError('Несъответствие на час и закъснение')
   if minutes and not m[2]: raise ValueError('Липсва втори час за проверка')
   track=re.search(r'Коловоз\s+([\w]+)',tail)
   rows.append(dict(train=train,direction=m[4].strip(),planned=planned.isoformat(),expected=expected.isoformat(),delay=minutes,track=track[1] if track else None,carrier='Непотвърден превозвач'))
  except (ValueError,OverflowError) as e:
   diagnostics.append(dict(train=train,kind=kind,reason=str(e),planned=m[1],reported=m[2],delay=delay[1] if 'delay' in locals() and delay else None))
 if not matches: raise ValueError('Няма разпознати влакове')
 return rows,source
def connections(a,b,now,minimum=5):
 result=[]
 for x in a:
  for y in b:
   if x['train'].split()[-1]==y['train'].split()[-1] or x['direction']==y['direction']: continue
   ap,dp,ae,de=[datetime.fromisoformat(v).timestamp() for v in (x['planned'],y['planned'],x['expected'],y['expected'])]; gap=(dp-ap)/60
   if not minimum<=gap<=120 or de<now.timestamp(): continue
   wait=max(0,math.ceil((ae+minimum*60-de)/60)); result.append(dict(incoming=x,outgoing=y,wait=wait,kind='Възможна, непотвърдена',within_limit=wait<=30))
 return sorted(result,key=lambda r:-r['wait'])
state={s:dict(error='Извън тестовия обхват' if s not in REGISTRY else 'Автоматичното извличане е изключено',connections=[]) for s in STATIONS}; lock=threading.Lock()
progress=dict(current=None, completed=0, total=len(REGISTRY), next_check=None, last_check=None)
checks={}
HISTORY=Path(os.getenv('HISTORY_PATH','rail_history.sqlite3'))
def record(s,value):
 if not value.get('updated'): return
 with sqlite3.connect(HISTORY) as db:
  db.execute('CREATE TABLE IF NOT EXISTS history (station TEXT, stamp TEXT, kind TEXT, train TEXT, planned TEXT, delay INTEGER, PRIMARY KEY(station,stamp,kind,train,planned))')
  for kind in ('arrivals','departures'):
   db.executemany('INSERT OR IGNORE INTO history VALUES (?,?,?,?,?,?)',[(s,value['updated'],kind,t['train'],t['planned'],t['delay']) for t in value.get(kind,[])])
  db.execute('DELETE FROM history WHERE stamp < ?',((datetime.now(TZ)-timedelta(days=7)).isoformat(),))
def history():
 if not HISTORY.exists(): return []
 with sqlite3.connect(HISTORY) as db:
  return [dict(zip(('station','stamp','kind','train','planned','delay'),r)) for r in db.execute('SELECT * FROM history ORDER BY stamp DESC LIMIT 200')]
def alternatives(r, departures, now):
 target=r['outgoing']['direction'].strip().casefold()
 earliest=max(datetime.fromisoformat(r['incoming']['expected'])+timedelta(minutes=5),now)
 return sorted([t for t in departures if t['direction'].strip().casefold()==target and t['train']!=r['outgoing']['train'] and datetime.fromisoformat(t['expected'])>=earliest],key=lambda t:t['expected'])[:3]
# Explicit opt-in; no unapproved bulk requests by default.
AUTO_VERIFY=os.getenv('AUTO_VERIFY_STATIONS')=='1'
PRIORITY=['Пловдив','Стара Загора','Карлово','Дъбово','Синдел','Каспичан','Левски','Червен бряг','Варна','Бургас','Русе','Перник']
verification={}
def fetch_board(station,slug,kind,diagnostics):
 url=BASE+slug+'/'+kind
 for attempt in range(2):
  try:
   with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'RailConnectBG/0.7'}),timeout=15) as f:
    if f.geturl()!=url: raise ValueError('Неочаквано пренасочване')
    html=f.read(2000001)
    if len(html)>2000000: raise ValueError('Прекалено голям отговор')
   rows,stamp=parse(html.decode('utf-8'),station,datetime.now(TZ),kind,diagnostics)
   if not rows: raise ValueError('Няма валидни записи')
   return rows,stamp
  except urllib.error.HTTPError as e:
   if e.code not in (408,500,502,503,504) or attempt: raise
  except (urllib.error.URLError,TimeoutError):
   if attempt: raise
  time.sleep(20)
def ordered_stations():
 # Every active station is scanned once per cycle; risk only changes order.
 return sorted(REGISTRY.items(),key=lambda item:not any(0<r['wait']<=30 for r in state[item[0]].get('connections',[]) if state[item[0]].get('updated') and (datetime.now(TZ)-datetime.fromisoformat(state[item[0]]['updated'])).total_seconds()<=300))
def verify_next():
 if not AUTO_VERIFY or len(REGISTRY)>=STAGE: return
 for station in dict.fromkeys(PRIORITY+STATIONS):
  if station in REGISTRY: continue
  previous=verification.get(station,{})
  if previous and time.time()-previous['time']<3600: continue
  slug=CANDIDATES[station]; errors=[]
  for kind in ('arrivals','departures'):
   try: fetch_board(station,slug,kind,[])
   except Exception as e: errors.append(kind+': '+str(e))
   time.sleep(10)
  with lock:
   verification[station]={'time':time.time(),'errors':errors}
   if not errors:
    VERIFIED[station]=slug; REGISTRY[station]=slug
    state[station]={'error':'Очаква първо сканиране','connections':[]}
  return
# No independent Ivkoni feed is configured. Adapter contract only.
class IvkoniAdapter:
 def boards(self,station):
  raise NotImplementedError('Няма потвърден източник от Ивкони Експрес')
def scan():
 while True:
  with lock: progress.update(completed=0,next_check=None,current="Проверка на адреси")
  verify_next()
  with lock: progress.update(total=len(REGISTRY))
  for s,slug in ordered_stations():
   with lock: progress.update(current=s); checks.setdefault(s,{})["last_attempt"]=datetime.now(TZ).isoformat()
   diagnostics=[]; rows={}; stamps=[]; errors=[]
   for kind in ('arrivals','departures'):
    url=BASE+slug+'/'+kind
    try:
     r,stamp=fetch_board(s,slug,kind,diagnostics); rows[kind]=r; stamps.append(stamp)
    except Exception as e: errors.append(dict(kind=kind,url=url,reason=str(e)))
    time.sleep(10)
   value=dict(updated=min(stamps).isoformat() if stamps else None,connections=connections(rows.get('arrivals',[]),rows.get('departures',[]),datetime.now(TZ)) if len(rows)==2 else [],error=None if stamps else 'Няма надеждни данни',arrivals=rows.get('arrivals',[]),departures=rows.get('departures',[]),diagnostics=diagnostics,errors=errors)
   for r in value['connections']: r['alternatives']=alternatives(r,value['departures'],datetime.now(TZ))
   try: record(s,value)
   except sqlite3.Error as e: value['history_error']=str(e)
   with lock:
    state[s]=value
    checks[s].update(last_check=datetime.now(TZ).isoformat(),errors=errors,valid_boards=len(rows))
    progress.update(completed=progress['completed']+1,last_check=checks[s]['last_check'])
  with lock: progress.update(current=None,next_check=(datetime.now(TZ)+timedelta(seconds=180)).isoformat())
  time.sleep(180)
class Handler(SimpleHTTPRequestHandler):
 def do_GET(self):
  self.path=urlsplit(self.path).path
  if self.path=='/health':
   self.send_response(200);self.end_headers();self.wfile.write(b'OK');return
  if self.path in ('/api/diagnostics','/api/history'):
   try:
    with lock: data=json.dumps(dict(progress=progress,checks=checks,registry=registry(),verification=verification,ivkoni='not_configured',enabled=os.getenv('ENABLE_LIVE')=='1') if self.path.endswith('diagnostics') else history(),ensure_ascii=False).encode()
    self.send_response(200)
   except sqlite3.Error:
    data=b'[]';self.send_response(503)
   self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data);return
  if self.path=='/api/registry':
   
   with lock: data=json.dumps(registry(),ensure_ascii=False).encode()
   self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.end_headers();self.wfile.write(data);return
  if self.path=='/api/status':
   with lock: data=json.dumps(state,ensure_ascii=False).encode()
   self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
  elif self.path in ('/','/index.html','/manual.html'): super().do_GET()
  else: self.send_error(404)
if __name__=='__main__':
 os.chdir(Path(__file__).parent)
 if os.getenv('ENABLE_LIVE')=='1': threading.Thread(target=scan,daemon=True).start()
 ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8765'))),Handler).serve_forever()
