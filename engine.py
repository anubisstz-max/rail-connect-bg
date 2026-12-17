import urllib.error,sqlite3,re,json,time,threading,urllib.request,os,math
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit, urljoin
from email.utils import parsedate_to_datetime
from contextlib import closing
TZ=ZoneInfo('Europe/Sofia'); BASE='https://live.bdz.bg/bg/'
STATIONS='София|София Север|Искър|Мездра|Червен бряг|Левски|Горна Оряховица|Русе|Каспичан|Варна|Карнобат|Бургас|Дъбово|Тулово|Стара Загора|Пловдив|Септември|Карлово|Перник|Дупница|Бойчиновци|Брусарци|Самуил|Синдел|Волуяк|Зимница|Димитровград|Нова Загора|Подуяне Пътническа|Радомир|Съединение|Долно Езерово|Комунари|Ветово|Царева ливада|Дряново|Ямбол|Крумово|Белозем'.split('|')
REGISTRY={'София':'sofia','Мездра':'mezdra','Горна Оряховица':'gorna-orjahovica'}
# Only the pilot addresses have evidence from earlier deployment.
PILOT=dict(REGISTRY)
SLUGS='sofia sofia-sever iskar mezdra cherven-brjag levski gorna-orjahovica ruse kaspichan varna karnobat burgas dabovo tulovo stara-zagora plovdiv septemvri karlovo pernik dupnica bojchinovci brusarci samuil sindel volujak zimnica dimitrovgrad nova-zagora podujane-patnicheska radomir saedinenie dolno-ezerovo komunari vetovo careva-livada drjanovo jambol krumovo belozem'.split()
CANDIDATES=dict(zip(STATIONS,SLUGS))
VERSION='0.7.1'
CONFIG_ERRORS=[]
def flag(name):
 raw=os.getenv(name,'0').strip()
 if raw not in ('0','1'): CONFIG_ERRORS.append(name+': очаква се 0 или 1')
 return raw=='1'
ENABLE_LIVE=flag('ENABLE_LIVE')
AUTO_VERIFY=flag('AUTO_VERIFY_STATIONS')
def mapping(name):
 try:
  value=json.loads(os.getenv(name,'{}'))
  if not isinstance(value,dict) or any(k not in STATIONS or not isinstance(v,str) or not re.fullmatch('[a-z0-9-]+',v) for k,v in value.items()):
   raise ValueError('невалидно съответствие')
  return value
 except ValueError as e:
  CONFIG_ERRORS.append(name+': '+str(e))
  return {}
try:
 STAGE=int(os.getenv('STATION_STAGE','3').strip())
 if not 3<=STAGE<=39: raise ValueError()
except ValueError:
 STAGE=3
 CONFIG_ERRORS.append('STATION_STAGE: очаква се число 3–39; използва се 3')
extra=mapping('VERIFIED_STATIONS_JSON')
CANDIDATES.update(mapping('STATION_CANDIDATES_JSON'))
CANDIDATES.update(extra)
VERIFIED=dict(PILOT,**extra)
REGISTRY={}
PRIORITY=['Пловдив','Стара Загора','Карлово','Дъбово','Синдел','Каспичан','Левски','Червен бряг','Варна','Бургас','Русе','Перник']
ORDER=list(dict.fromkeys(list(PILOT)+PRIORITY+STATIONS))
verification={}
storage_error=None
source_pause={'until':0,'reason':None}
def data_path(value):
 p=Path(value).expanduser()
 return p if p.is_absolute() else Path(__file__).resolve().parent/p
HISTORY=data_path(os.getenv('HISTORY_PATH','rail_history.sqlite3'))
REGISTRY_PATH=data_path(os.getenv('REGISTRY_PATH',str(HISTORY)))
def connect_registry():
 db=sqlite3.connect(REGISTRY_PATH,timeout=10)
 try:
  db.execute('CREATE TABLE IF NOT EXISTS station_verification (station TEXT PRIMARY KEY, payload TEXT NOT NULL)')
  db.execute('CREATE TABLE IF NOT EXISTS source_control (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
  return db
 except Exception:
  db.close()
  raise
def save_verification(station,details):
 global storage_error
 try:
  with closing(connect_registry()) as db, db:
   db.execute('INSERT OR REPLACE INTO station_verification VALUES (?,?)',(station,json.dumps(details,ensure_ascii=False)))
  storage_error=None
  return True
 except (sqlite3.Error,OSError) as e:
  storage_error=str(e)
  return False
def save_pause():
 global storage_error
 try:
  with closing(connect_registry()) as db, db:
   db.execute('INSERT OR REPLACE INTO source_control VALUES (1,?)',(json.dumps(source_pause),))
 except (sqlite3.Error,OSError) as e:
  storage_error=str(e)
def restore_registry():
 global storage_error
 if not REGISTRY_PATH.exists(): return
 try:
  with closing(connect_registry()) as db:
   for s,payload in db.execute('SELECT station,payload FROM station_verification'):
    if s not in STATIONS: continue
    v=json.loads(payload)
    if not isinstance(v,dict) or v.get('candidate')!=CANDIDATES[s]: continue
    if not isinstance(v.get('time'),(int,float)) or not isinstance(v.get('failures'),int): continue
    if v.get('address_verified') is not True and not isinstance(v.get('next_retry'),(int,float)): continue
    verification[s]=dict(v,persisted=True)
    slug=v.get('slug')
    if v.get('address_verified') is True and isinstance(slug,str) and re.fullmatch('[a-z0-9-]+',slug) and s not in extra and s not in PILOT:
     VERIFIED[s]=slug
   row=db.execute('SELECT payload FROM source_control WHERE id=1').fetchone()
   if row:
    v=json.loads(row[0])
    if isinstance(v,dict) and isinstance(v.get('until'),(float,int)) and math.isfinite(v['until']):
     source_pause.update(v)
 except (sqlite3.Error,OSError,ValueError,TypeError) as e:
  storage_error=str(e)
def fill_stage():
 for s in ORDER:
  if len(REGISTRY)>=STAGE: break
  if s in VERIFIED: REGISTRY[s]=VERIFIED[s]
restore_registry()
fill_stage()
def registry():
 return {s:dict(slug=VERIFIED.get(s,CANDIDATES[s]),candidate=CANDIDATES[s],verified=s in VERIFIED,active=s in REGISTRY and ENABLE_LIVE,
  origin='manual' if s in extra else 'pilot' if s in PILOT else 'automatic' if s in VERIFIED else None,
  status='active' if s in REGISTRY and ENABLE_LIVE else 'live_disabled' if s in REGISTRY else 'stage_limit' if s in VERIFIED else 'pending') for s in STATIONS}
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
state={s:dict(error='Извън тестовия обхват' if s not in REGISTRY else 'Очаква първо сканиране' if ENABLE_LIVE else 'Автоматичното извличане е изключено',connections=[]) for s in STATIONS}; lock=threading.Lock()
progress=dict(current=None, completed=0, total=len(REGISTRY), next_check=None, last_check=None)
checks={}
def record(s,value):
 if not value.get('updated'): return
 with closing(sqlite3.connect(HISTORY)) as db, db:
  db.execute('CREATE TABLE IF NOT EXISTS history (station TEXT, stamp TEXT, kind TEXT, train TEXT, planned TEXT, delay INTEGER, PRIMARY KEY(station,stamp,kind,train,planned))')
  for kind in ('arrivals','departures'):
   db.executemany('INSERT OR IGNORE INTO history VALUES (?,?,?,?,?,?)',[(s,value['updated'],kind,t['train'],t['planned'],t['delay']) for t in value.get(kind,[])])
  db.execute('DELETE FROM history WHERE stamp < ?',((datetime.now(TZ)-timedelta(days=7)).isoformat(),))
def history():
 if not HISTORY.exists(): return []
 with closing(sqlite3.connect(HISTORY)) as db, db:
  if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='history'").fetchone(): return []
  return [dict(zip(('station','stamp','kind','train','planned','delay'),r)) for r in db.execute('SELECT * FROM history ORDER BY stamp DESC LIMIT 200')]
def alternatives(r, departures, now):
 target=r['outgoing']['direction'].strip().casefold()
 earliest=max(datetime.fromisoformat(r['incoming']['expected'])+timedelta(minutes=5),now)
 return sorted([t for t in departures if t['direction'].strip().casefold()==target and t['train']!=r['outgoing']['train'] and datetime.fromisoformat(t['expected'])>=earliest],key=lambda t:t['expected'])[:3]
# Serial requests; respect source throttling and never guess a verified station.
REQUEST_GAP=10
RETRY_DELAY=20
CYCLE_DELAY=180
MAX_BODY=2000000
KINDS=('arrivals','departures')
class BoardError(ValueError):
 def __init__(self,code,reason,**details):
  super().__init__(reason); self.code=code; self.details=details
 def info(self):
  return dict(code=self.code,reason=str(self),**self.details)
class Headings(HTMLParser):
 def __init__(self):
  super().__init__(); self.parts={}; self.tag=None
 def handle_starttag(self,t,a):
  if t in ('title','h1','h2'): self.tag=t; self.parts.setdefault(t,[]).append('')
 def handle_endtag(self,t):
  if t==self.tag: self.tag=None
 def handle_data(self,d):
  if self.tag: self.parts[self.tag][-1]+=d
def norm(s): return ' '.join(s.split()).casefold()
def identify(html,station,kind):
 h=Headings();h.feed(html)
 title=norm('Пристигащи' if kind=='arrivals' else 'Заминаващи')
 titles=[norm(x.split('|')[0]) for x in h.parts.get('title',[])]
 stations=[norm(x) for x in h.parts.get('h1',[])]
 if stations and norm(station) not in stations:
  raise BoardError('wrong_station','Заглавието е за друга гара',observed=stations)
 if norm(station) not in stations or title+' '+norm(station) not in titles or title not in [norm(x) for x in h.parts.get('h2',[])]:
  raise BoardError('unknown_format','Липсва еднозначно заглавие на гарата и таблото')
def board_slug(url,kind):
 p=urlsplit(url)
 if p.scheme!='https' or p.netloc!='live.bdz.bg' or p.query or p.fragment:
  raise BoardError('unsafe_redirect','Адрес извън разрешения източник')
 m=re.fullmatch(r'/bg/([a-z0-9-]+)/'+kind+'/?',p.path)
 if not m: raise BoardError('wrong_endpoint','Адресът не е табло от очаквания вид')
 return m[1]
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,newurl): return None
def open_request(url):
 return urllib.request.build_opener(NoRedirect()).open(urllib.request.Request(url,headers={'User-Agent':'RailConnectBG/'+VERSION}),timeout=15)
last_request_end=None
def request_once(url):
 global last_request_end
 if time.time()<source_pause['until']:
  raise BoardError('source_paused','Източникът е в защитна пауза',retry_at=source_pause['until'])
 if last_request_end is not None:
  time.sleep(max(0,REQUEST_GAP-(time.monotonic()-last_request_end)))
 try:
  with open_request(url) as f:
   final=f.geturl()
   if final!=url: raise BoardError('unsafe_redirect','Непроверено пренасочване')
   body=f.read(MAX_BODY+1)
   if len(body)>MAX_BODY: raise BoardError('oversize','Прекалено голям отговор')
   try: return body.decode('utf-8-sig')
   except UnicodeError: raise BoardError('unknown_format','Неразпозната кодировка')
 finally: last_request_end=time.monotonic()
def pause_source(reason,seconds):
 with lock:
  source_pause.update(until=max(source_pause['until'],time.time()+seconds),reason=reason)
  save_pause()
def retry_after(headers):
 raw=(headers or {}).get('Retry-After','')
 try: return max(0,int(raw))
 except (ValueError,TypeError):
  try: return max(0,parsedate_to_datetime(raw).timestamp()-time.time())
  except (ValueError,TypeError,OverflowError): return 0
def http_error(e):
 code=e.code
 if code==429:
  pause_source('rate_limited',max(900,retry_after(e.headers)))
  return BoardError('rate_limited','HTTP 429: ограничение на заявките',http_status=code,retry_at=source_pause['until'])
 if code in (401,403):
  pause_source('access_denied',max(3600,retry_after(e.headers)))
  return BoardError('access_denied',f'HTTP {code}: достъпът е отказан',http_status=code,retry_at=source_pause['until'])
 if code in (404,410): return BoardError('not_found',f'HTTP {code}: адресът не е намерен',http_status=code)
 if code in (408,425,500,502,503,504):
  if retry_after(e.headers):
   pause_source('temporary_http',max(180,retry_after(e.headers)))
  return BoardError('temporary_http',f'HTTP {code}: временна грешка',http_status=code,retry_at=source_pause['until'])
 return BoardError('http_error',f'HTTP {code}',http_status=code)
def get_html(slug,kind):
 url=BASE+slug+'/'+kind
 for attempt in range(1,3):
  target=url
  try:
   for hop in range(2):
    try:
     html=request_once(target)
     return html,board_slug(target,kind),attempt,target
    except urllib.error.HTTPError as e:
     if e.code in (301,302,307,308) and hop==0 and e.headers and e.headers.get('Location'):
      target=urljoin(target,e.headers['Location']);e.close();board_slug(target,kind);continue
     err=http_error(e);e.close();raise err
  except (urllib.error.URLError,TimeoutError,ConnectionError) as e:
   err=BoardError('network_error','Мрежова грешка: '+str(e))
  except BoardError as e: err=e
  err.details.update(attempts=attempt,url=target)
  if err.code not in ('network_error','temporary_http') or time.time()<source_pause['until']: raise err
  if attempt==2:
   pause_source(err.code,180);err.details['retry_at']=source_pause['until'];raise err
  time.sleep(RETRY_DELAY)
def inspect_board(station,slug,kind,diagnostics):
 html,canonical,attempt,url=get_html(slug,kind)
 try: identify(html,station,kind)
 except BoardError as e:
  e.details.update(url=url,attempts=attempt);raise
 result=dict(address_verified=True,slug=canonical,url=url,attempts=attempt,code='valid_data',reason='Валидни данни',rows=0)
 try:
  rows,stamp=parse(html,station,datetime.now(TZ),kind,diagnostics)
  if not rows:
   result.update(code='invalid_rows',reason='Няма валидни записи')
  else:
   result['rows']=len(rows)
   return result,rows,stamp
 except ValueError as e:
  result.update(code='stale_data' if str(e)=='Остарели данни' else 'no_rows' if str(e)=='Няма разпознати влакове' else 'unknown_data',reason=str(e))
 return result,[],None
def fetch_board(station,slug,kind,diagnostics):
 info,rows,stamp=inspect_board(station,slug,kind,diagnostics)
 if info['code']!='valid_data': raise BoardError(info['code'],info['reason'],address_verified=True)
 return rows,stamp
def ordered_stations():
 # Each active station is scanned once per cycle; risk only changes order.
 return sorted(REGISTRY.items(),key=lambda item:not any(0<r['wait']<=30 for r in state.get(item[0],{}).get('connections',[]) if state.get(item[0],{}).get('updated') and (datetime.now(TZ)-datetime.fromisoformat(state[item[0]]['updated'])).total_seconds()<=300))
def verify_next():
 if not ENABLE_LIVE or not AUTO_VERIFY or len(REGISTRY)>=STAGE or time.time()<source_pause['until']: return
 due=[s for s in ORDER if s not in VERIFIED and (verification.get(s,{}).get('next_retry') or 0)<=time.time()]
 if not due: return
 station=min(due,key=lambda s:verification.get(s,{}).get('time',0))
 slug=CANDIDATES[station];boards={};errors=[]
 for kind in KINDS:
  try:
   info,_,_=inspect_board(station,slug,kind,[])
  except BoardError as e:
   info=dict(address_verified=False,**e.info())
  boards[kind]=info
  if not info['address_verified']: errors.append(kind+': '+info['reason'])
  if time.time()<source_pause['until']: break
 verified=len(boards)==2 and all(v['address_verified'] for v in boards.values()) and len({v['slug'] for v in boards.values()})==1
 if len(boards)==2 and not errors and not verified: errors.append('Двете табла посочват различни адреси')
 old=verification.get(station,{})
 failures=0 if verified else old.get('failures',0)+1
 codes={v['code'] for v in boards.values()}
 cooldown=86400 if codes & {'not_found','wrong_station','wrong_endpoint','unsafe_redirect'} else min(3600,300*2**min(failures-1,4)) if failures else 0
 now=time.time()
 details=dict(time=now,candidate=slug,slug=next(iter(boards.values())).get('slug',slug),address_verified=verified,boards=boards,errors=errors,failures=failures,next_retry=None if verified else max(now+cooldown,source_pause['until']))
 with lock:
  persisted=save_verification(station,details)
  verification[station]=dict(details,persisted=persisted)
  if verified and persisted:
   VERIFIED[station]=details['slug'];fill_stage()
   state[station]={'error':'Очаква първо сканиране','connections':[]}
  elif verified:
   # Retry persistence on a future cycle; do not activate an unsaved discovery.
   verification[station].update(address_verified=False,next_retry=now+300,errors=['Неуспешен запис в регистъра'])
# No independent Ivkoni feed is configured. Adapter contract only.
class IvkoniAdapter:
 def boards(self,station):
  raise NotImplementedError('Няма потвърден източник от Ивкони Експрес')
def scan_cycle():
 with lock: progress.update(completed=0,next_check=None,current="Проверка на адреси")
 verify_next()
 with lock: progress.update(total=len(REGISTRY))
 for s,slug in ordered_stations():
  if time.time()<source_pause['until']: break
  with lock: progress.update(current=s); checks.setdefault(s,{})["last_attempt"]=datetime.now(TZ).isoformat()
  diagnostics=[]; rows={}; stamps=[]; errors=[]; boards={}
  for kind in KINDS:
   url=BASE+slug+'/'+kind
   try:
    info,r,stamp=inspect_board(s,slug,kind,diagnostics)
    boards[kind]=info
    if stamp is not None: rows[kind]=r;stamps.append(stamp)
    else: errors.append(dict(kind=kind,**info))
   except BoardError as e:
    info=dict(address_verified=False,**e.info());boards[kind]=info
    errors.append(dict(info,kind=kind,url=info.get('url',url)))
   if time.time()<source_pause['until']: break
  now=datetime.now(TZ)
  fresh=len(rows)==2 and all(abs((now-t).total_seconds())<=300 for t in stamps)
  value=dict(updated=min(stamps).isoformat() if stamps else None,connections=connections(rows.get('arrivals',[]),rows.get('departures',[]),now) if fresh else [],error=None if fresh else 'Непълни или остарели данни',arrivals=rows.get('arrivals',[]),departures=rows.get('departures',[]),diagnostics=diagnostics,errors=errors)
  for r in value['connections']: r['alternatives']=alternatives(r,value['departures'],now)
  try: record(s,value)
  except sqlite3.Error as e: value['history_error']=str(e)
  with lock:
   state[s]=value
   checks[s].update(last_check=now.isoformat(),errors=errors,valid_boards=len(rows),boards=boards)
   progress.update(completed=progress['completed']+1,last_check=checks[s]['last_check'])
def scan():
 while True:
  try:
   scan_cycle()
   with lock: progress.pop('scan_error',None)
  except Exception as e:
   with lock: progress['scan_error']=str(e)
  delay=min(3600,max(CYCLE_DELAY,source_pause['until']-time.time()))
  with lock: progress.update(current=None,next_check=(datetime.now(TZ)+timedelta(seconds=delay)).isoformat())
  time.sleep(delay)
def diagnostic_snapshot():
 return dict(version=VERSION,progress=progress,checks=checks,registry=registry(),verification=verification,ivkoni='not_configured',enabled=ENABLE_LIVE,auto_verify=AUTO_VERIFY,stage=STAGE,verified_count=len(VERIFIED),active_count=len(REGISTRY) if ENABLE_LIVE else 0,source_pause=source_pause,storage_error=storage_error,registry_path=str(REGISTRY_PATH),config_errors=CONFIG_ERRORS,request_gap=REQUEST_GAP)
class Handler(SimpleHTTPRequestHandler):
 def do_GET(self):
  self.path=urlsplit(self.path).path
  if self.path=='/health':
   self.send_response(200);self.end_headers();self.wfile.write(b'OK');return
  if self.path in ('/api/diagnostics','/api/history'):
   try:
    with lock: data=json.dumps(diagnostic_snapshot() if self.path.endswith('diagnostics') else history(),ensure_ascii=False).encode()
    self.send_response(200)
   except sqlite3.Error:
    data=b'[]';self.send_response(503)
   self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data);return
  if self.path in ('/api/registry','/api/verified-addresses'):
   
   with lock: data=json.dumps(VERIFIED if self.path=='/api/verified-addresses' else registry(),ensure_ascii=False).encode()
   self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data);return
  if self.path=='/api/status':
   with lock: data=json.dumps(state,ensure_ascii=False).encode()
   self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
  elif self.path in ('/','/index.html','/manual.html'): super().do_GET()
  else: self.send_error(404)
if __name__=='__main__':
 os.chdir(Path(__file__).parent)
 if ENABLE_LIVE: threading.Thread(target=scan,daemon=True).start()
 ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8765'))),Handler).serve_forever()
