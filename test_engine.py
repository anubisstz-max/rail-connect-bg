import unittest
from datetime import datetime
from engine import connections, TZ
class Test(unittest.TestCase):
 def test_wait(self):
  now=datetime(2026,12,17,13,0,tzinfo=TZ)
  def row(n,d,p,e):
   return dict(train=n,direction=d,planned=now.replace(hour=p//60,minute=p%60).isoformat(),expected=now.replace(hour=e//60,minute=e%60).isoformat())
  for delay,w in [(0,0),(45,30),(46,31)]:
   a=row('БВ 1','A',800,800+delay);b=row('ПВ 2','B',820,820)
   self.assertEqual(connections([a],[b],now)[0]['wait'],w)
