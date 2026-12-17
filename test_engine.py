import unittest
from engine import *
class Tests(unittest.TestCase):
 def test_parse(self):
  now=datetime(2026,12,17,14,0,tzinfo=TZ)
  html='<h1>Мездра</h1><h2>Пристигащи</h2><div>13:50</div><div>14:25</div><div>София</div><div>ЕВ 201</div><div>Коловоз 4</div><div>Закъснение 35 мин.</div>Информацията за движението Данни към 14:00'
  rows,_=parse(html,'Мездра',now,'arrivals');self.assertEqual(rows[0]['delay'],35);self.assertEqual(rows[0]['track'],'4')
  for wait in (0,30,31):
   a=rows[0].copy(); b=dict(train='ПВ 123',direction='Видин',planned=(now+timedelta(minutes=30-wait)).isoformat(),expected=(now+timedelta(minutes=30-wait)).isoformat()); a['planned']=(now-timedelta(minutes=40)).isoformat();self.assertEqual(connections([a],[b],now-timedelta(minutes=2))[0]['wait'],wait)
 def test_stale(self):
  with self.assertRaises(ValueError):parse('Мездра Пристигащи Данни към 12:00','Мездра',datetime(2026,12,17,14,0,tzinfo=TZ),'arrivals')
if __name__=='__main__':unittest.main()
