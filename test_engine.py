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
if __name__=='__main__':unittest.main()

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
