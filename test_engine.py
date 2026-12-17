import unittest
from engine import *
class Tests(unittest.TestCase):
 def setUp(self): self.now=datetime(2026,12,17,23,55,tzinfo=TZ)
 def parse_rows(self,body):
  d=[]; r,_=parse('Мездра Пристигащи '+body+' Информацията за движението Данни към 23:55','Мездра',self.now,'arrivals',d);return r,d
 def test_midnight(self):
  r,d=self.parse_rows('23:50 00:25 София БВ 201 Закъснение 35 мин.');self.assertEqual(r[0]['expected'],'2026-12-18T00:25:00+02:00');self.assertFalse(d)
 def test_isolation(self):
  r,d=self.parse_rows('23:50 00:20 София БВ 201 Закъснение 35 мин. 23:55 Видин ПВ 202');self.assertEqual(r[0]['train'],'ПВ 202');self.assertEqual(d[0]['train'],'БВ 201')
 def test_zero(self):
  r,d=self.parse_rows('23:50 23:50 София БВ 201 Закъснение 0 мин.');self.assertEqual(r[0]['delay'],0)
 def test_missing_time(self):
  r,d=self.parse_rows('23:50 София БВ 201 Закъснение 35 мин.');self.assertFalse(r);self.assertEqual(len(d),1)
 def test_cancelled(self):
  r,d=self.parse_rows('23:50 София БВ 201 отменен');self.assertFalse(r);self.assertIsNone(d[0]['delay'])
 def test_stale(self):
  with self.assertRaises(ValueError):parse('Мездра Пристигащи Данни към 12:00','Мездра',self.now,'arrivals')
 def test_limit(self):
  for wait in (0,30,31):
   a=dict(train='БВ 1',direction='София',planned=(self.now-timedelta(minutes=40)).isoformat(),expected=(self.now+timedelta(minutes=30)).isoformat());b=dict(train='ПВ 2',direction='Видин',planned=(self.now+timedelta(minutes=35-wait)).isoformat(),expected=(self.now+timedelta(minutes=35-wait)).isoformat());r=connections([a],[b],self.now)[0];self.assertEqual(r['wait'],wait);self.assertEqual(r['within_limit'],wait<=30)
 def test_registry(self):
  self.assertEqual(len(registry()),39);self.assertEqual(len(CANDIDATES),39);self.assertEqual(CANDIDATES['Горна Оряховица'],'gorna-orjahovica');self.assertEqual(len(REGISTRY),3)
 def test_stage(self):
  import subprocess,sys
  env=dict(os.environ,VERIFIED_STATIONS_JSON='{"Варна":"varna"}',STATION_STAGE='4')
  subprocess.run([sys.executable,'-c','import engine; assert len(engine.REGISTRY)==4'],env=env,check=True)

class UpgradeTests(unittest.TestCase):
 def test_alternatives(self):
  now=datetime(2026,12,17,20,tzinfo=TZ)
  r={'incoming':{'expected':now.isoformat()},'outgoing':{'train':'1','direction':'Варна'}}
  t={'train':'2','direction':'Варна','expected':(now+timedelta(minutes=6)).isoformat()}
  self.assertEqual(alternatives(r,[t],now),[t])
  self.assertEqual(alternatives(r,[dict(t,direction='Бургас')],now),[])
 def test_history(self):
  import tempfile,engine
  from unittest.mock import patch
  with tempfile.TemporaryDirectory() as d,patch.object(engine,'HISTORY',Path(d)/'test.db'):
   stamp=datetime.now(TZ).isoformat();v={'updated':stamp,'arrivals':[{'train':'1','planned':stamp,'delay':10}]}
   record('София',v);record('София',v);self.assertEqual(len(history()),1)


import tempfile, subprocess, sys
from unittest.mock import patch, MagicMock
import engine

def board(station='Пловдив',kind='arrivals',body='23:50 София БВ 201',stamp='23:55'):
 title='Пристигащи' if kind=='arrivals' else 'Заминаващи'
 return f'<title>{title} {station} | БДЖ Пътнически превози</title><h1>{station}</h1><h2>{title}</h2><main>{body}</main>Информацията за движението Данни към {stamp}'

class VerificationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.db=Path(self.tmp.name)/'registry.db'
  cfg=dict(ENABLE_LIVE=True,AUTO_VERIFY=True,STAGE=6,REGISTRY=dict(PILOT),VERIFIED=dict(PILOT),verification={},state={},REGISTRY_PATH=self.db,source_pause={'until':0,'reason':None},last_request_end=None,storage_error=None)
  self.p=patch.multiple(engine,**cfg);self.p.start();self.addCleanup(self.p.stop)
  self.sleep=patch.object(engine.time,'sleep');self.sleep.start();self.addCleanup(self.sleep.stop)
 def inspect(self,station,slug,kind,diagnostics):
  return dict(address_verified=True,slug=slug,code='no_rows',reason='Няма влакове',rows=0),[],None
 def test_empty_address_verified(self):
  with patch.object(engine,'get_html',return_value=(board(body=''), 'plovdiv',1,BASE+'plovdiv/arrivals')):
   info,rows,stamp=inspect_board('Пловдив','plovdiv','arrivals',[])
  self.assertTrue(info['address_verified']); self.assertFalse(rows);self.assertIsNone(stamp)
  self.assertIn(info['code'],('stale_data','no_rows'))
 def test_wrong_station_even_if_in_body(self):
  with self.assertRaises(BoardError) as e:
   identify(board(station='София Север',body='София'), 'София','arrivals')
  self.assertEqual(e.exception.code,'wrong_station')
 def test_wrong_board(self):
  with self.assertRaises(BoardError):identify(board(kind='departures'),'Пловдив','arrivals')
 def test_unknown_html(self):
  with self.assertRaises(BoardError):identify('<p>Пловдив Пристигащи</p>','Пловдив','arrivals')
 def test_stale_board(self):
  old= (datetime.now(TZ)-timedelta(hours=1)).strftime('%H:%M')
  with patch.object(engine,'get_html',return_value=(board(stamp=old),'plovdiv',1,BASE+'plovdiv/arrivals')):
   info,rows,stamp=inspect_board('Пловдив','plovdiv','arrivals',[])
  self.assertEqual(info['code'],'stale_data');self.assertTrue(info['address_verified']);self.assertFalse(rows)
 def test_fresh_valid(self):
  now=datetime.now(TZ).strftime('%H:%M')
  with patch.object(engine,'get_html',return_value=(board(body=now+' София БВ 201',stamp=now),'plovdiv',1,BASE+'plovdiv/arrivals')):
   info,rows,stamp=inspect_board('Пловдив','plovdiv','arrivals',[])
  self.assertEqual(info['code'],'valid_data');self.assertEqual(rows[0]['train'],'БВ 201')
 def test_stage_and_restart(self):
  with patch.object(engine,'inspect_board',side_effect=self.inspect) as call:
   for _ in range(5):verify_next()
  self.assertEqual(call.call_count,6);self.assertEqual(len(engine.REGISTRY),6)
  self.assertTrue(engine.verification['Пловдив']['persisted'])
  env=dict(os.environ,REGISTRY_PATH=str(self.db),STATION_STAGE='4',ENABLE_LIVE='1',AUTO_VERIFY_STATIONS='0',VERIFIED_STATIONS_JSON='{}')
  subprocess.run([sys.executable,'-c','import engine; assert len(engine.VERIFIED)==6; assert len(engine.REGISTRY)==4; assert engine.verification["Пловдив"]["persisted"]'],env=env,check=True)
 def test_failure_fairness(self):
  with patch.object(engine,'inspect_board',side_effect=BoardError('not_found','HTTP 404')) as call:
   verify_next();verify_next()
  self.assertEqual(len(engine.REGISTRY),3); self.assertEqual(call.call_args_list[2].args[0],'Стара Загора')
  self.assertGreater(engine.verification['Пловдив']['next_retry'],time.time()+80000)
 def test_retry_after_cooldown(self):
  with patch.object(engine,'inspect_board',side_effect=BoardError('unknown_format','unknown')):
   verify_next()
  engine.verification['Пловдив']['next_retry']=0
  for s in engine.ORDER:
   if s not in engine.VERIFIED and s!='Пловдив': engine.verification[s]={'next_retry':time.time()+1000}
  with patch.object(engine,'inspect_board',side_effect=self.inspect) as call: verify_next()
  self.assertEqual(call.call_count,2);self.assertIn('Пловдив',engine.REGISTRY)
 def test_partial_identity(self):
  with patch.object(engine,'inspect_board',side_effect=[self.inspect('Пловдив','plovdiv','arrivals',[]),BoardError('wrong_station','wrong')]):
   verify_next()
  self.assertNotIn('Пловдив',engine.REGISTRY)
 def test_different_canonical(self):
  with patch.object(engine,'inspect_board',side_effect=[self.inspect('Пловдив','plovdiv','arrivals',[]),self.inspect('Пловдив','other','departures',[])]):
   verify_next()
  self.assertNotIn('Пловдив',engine.REGISTRY)
 def test_canonical_saved(self):
  with patch.object(engine,'inspect_board',side_effect=lambda s,slug,k,d:self.inspect(s,'plovdiv-central',k,d)):
   verify_next()
  self.assertEqual(engine.REGISTRY['Пловдив'],'plovdiv-central')
 def test_storage_failure(self):
  with patch.object(engine,'REGISTRY_PATH',self.db/'missing'/'registry.db'),patch.object(engine,'inspect_board',side_effect=self.inspect):
   verify_next()
  self.assertNotIn('Пловдив',engine.REGISTRY);self.assertTrue(engine.storage_error)
 def test_disabled(self):
  with patch.object(engine,'ENABLE_LIVE',False),patch.object(engine,'inspect_board') as call:verify_next()
  call.assert_not_called()
  with patch.object(engine,'AUTO_VERIFY',False),patch.object(engine,'inspect_board') as call:verify_next()
  call.assert_not_called()
 def test_network_retry(self):
  with patch.object(engine,'request_once',side_effect=[urllib.error.URLError('temporary'),board()]) as call:
   self.assertEqual(get_html('plovdiv','arrivals')[2],2)
  self.assertEqual(call.call_count,2)
 def http(self,code,headers=None):
  return urllib.error.HTTPError('url',code,'test',headers or {},None)
 def test_404(self):
  with patch.object(engine,'request_once',side_effect=self.http(404)) as call:
   with self.assertRaises(BoardError) as e:get_html('plovdiv','arrivals')
  self.assertEqual(e.exception.code,'not_found');self.assertEqual(call.call_count,1)
 def test_429_global(self):
  with patch.object(engine,'request_once',side_effect=self.http(429,{'Retry-After':'1200'})) as call:
   with self.assertRaises(BoardError) as e:get_html('plovdiv','arrivals')
  self.assertEqual(e.exception.code,'rate_limited');self.assertEqual(call.call_count,1)
  self.assertGreater(engine.source_pause['until'],time.time()+1190)
  with patch.object(engine,'open_request') as call:
   with self.assertRaises(BoardError):request_once(BASE+'sofia/arrivals')
  call.assert_not_called()
  with patch.object(engine,'source_pause',{'until':0,'reason':None}):
   restore_registry();self.assertGreater(engine.source_pause['until'],time.time())
 def test_403_global(self):
  with patch.object(engine,'request_once',side_effect=self.http(403)) as call:
   with self.assertRaises(BoardError) as e:get_html('plovdiv','arrivals')
  self.assertEqual(e.exception.code,'access_denied');self.assertEqual(call.call_count,1)
  self.assertGreater(engine.source_pause['until'],time.time()+3590)
 def test_503_retry_after(self):
  with patch.object(engine,'request_once',side_effect=self.http(503,{'Retry-After':'600'})) as call:
   with self.assertRaises(BoardError):get_html('plovdiv','arrivals')
  self.assertEqual(call.call_count,1)
  self.assertGreater(engine.source_pause['until'],time.time()+590)
 def test_503_retry_exhausted(self):
  with patch.object(engine,'request_once',side_effect=self.http(503)) as call:
   with self.assertRaises(BoardError):get_html('plovdiv','arrivals')
  self.assertEqual(call.call_count,2);self.assertGreater(engine.source_pause['until'],time.time())
 def test_unsafe_redirect(self):
  with patch.object(engine,'request_once',side_effect=self.http(302,{'Location':'https://example.com/bg/plovdiv/arrivals'})) as call:
   with self.assertRaises(BoardError):get_html('plovdiv','arrivals')
  self.assertEqual(call.call_count,1)
 def test_safe_redirect(self):
  with patch.object(engine,'request_once',side_effect=[self.http(301,{'Location':'/bg/plovdiv-central/arrivals'}),board()]) as call:
   self.assertEqual(get_html('plovdiv','arrivals')[1],'plovdiv-central')
  self.assertEqual(call.call_count,2)
 def test_pause_skips_scan(self):
  engine.source_pause['until']=time.time()+900
  with patch.object(engine,'inspect_board') as call:scan_cycle()
  call.assert_not_called()
 def test_all_39_stage(self):
  with patch.object(engine,'STAGE',39),patch.object(engine,'inspect_board',side_effect=self.inspect):
   for _ in range(40):verify_next()
  self.assertEqual(len(engine.REGISTRY),39)
 def test_history_with_registry_only(self):
  save_verification('Пловдив',{})
  with patch.object(engine,'HISTORY',self.db):self.assertEqual(history(),[])
 def test_invalid_config(self):
  env=dict(os.environ,STATION_STAGE='bad',VERIFIED_STATIONS_JSON='[]',REGISTRY_PATH=str(self.db),ENABLE_LIVE='bad')
  subprocess.run([sys.executable,'-c','import engine; assert engine.STAGE==3; assert not engine.ENABLE_LIVE; assert len(engine.CONFIG_ERRORS)==3'],env=env,check=True)

 def test_scan_valid_and_partial(self):
  now=datetime.now(TZ)
  def result(s,slug,k,d):
   if s=='София' and k=='departures': raise BoardError('not_found','missing')
   row=dict(train='БВ 1' if k=='arrivals' else 'БВ 2',direction='София' if k=='arrivals' else 'Варна',planned=(now+timedelta(minutes=10 if k=='arrivals' else 20)).isoformat(),expected=(now+timedelta(minutes=10 if k=='arrivals' else 20)).isoformat(),delay=0)
   return dict(address_verified=True,code='valid_data',reason='ok'),[row],now
  with patch.object(engine,'HISTORY',self.db),patch.object(engine,'AUTO_VERIFY',False),patch.object(engine,'inspect_board',side_effect=result),patch.object(engine,'checks',{}):
   scan_cycle()
   self.assertEqual(len(engine.state['София']['connections']),0)
   self.assertEqual(engine.checks['София']['valid_boards'],1)
   self.assertEqual(len(engine.state['Мездра']['connections']),1)
   self.assertEqual(engine.checks['Мездра']['valid_boards'],2)
 def test_429_stops_second_board(self):
  def blocked(*args):
   pause_source('rate_limited',900)
   raise BoardError('rate_limited','429')
  with patch.object(engine,'inspect_board',side_effect=blocked) as call:verify_next()
  self.assertEqual(call.call_count,1);self.assertEqual(len(engine.REGISTRY),3)
 def test_request_pacing(self):
  f=MagicMock();f.geturl.return_value=BASE+'plovdiv/arrivals';f.read.return_value=b'ok'
  ctx=MagicMock();ctx.__enter__.return_value=f
  engine.last_request_end=time.monotonic()
  with patch.object(engine,'open_request',return_value=ctx):
   self.assertEqual(request_once(BASE+'plovdiv/arrivals'),'ok')
  self.assertGreater(self.sleep.target.sleep.call_args.args[0],9)
 def test_candidate_changed_not_restored(self):
  with patch.object(engine,'inspect_board',side_effect=self.inspect):verify_next()
  candidates=dict(CANDIDATES,Пловдив='different')
  with patch.object(engine,'CANDIDATES',candidates),patch.object(engine,'VERIFIED',dict(PILOT)),patch.object(engine,'verification',{}):
   restore_registry();self.assertNotIn('Пловдив',engine.VERIFIED)

if __name__=='__main__':unittest.main()
