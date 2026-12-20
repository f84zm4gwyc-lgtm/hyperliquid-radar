import unittest, macro_context as m
from datetime import datetime
class Macro(unittest.TestCase):
 def setUp(self):
    m.CACHE.clear()
    self.d=datetime(2026,12,1,tzinfo=m.NY)
 def tearDown(self):m.CACHE.clear()
 def test_double(self):
    raw=b'<tr>Year 2026</tr><tr>December 23 8:30 AM News GDP (Third Estimate)</tr><tr>December 23 8:30 AM News Personal Income and Outlays</tr>'
    a=m.parse_schedule(raw,'BEA',self.d,m.BEA)
    self.assertEqual(len(a),2)
    t=a[0]['at']
    self.assertEqual(datetime.fromtimestamp(t,m.PARIS).hour,14)
    m.CACHE['BEA',m.BEA]=(t-3600,a,True)
    self.assertEqual(len([v for v in m.summary(t-1)['events'] if v['at']==t]),2)
    self.assertEqual(m.summary(t-3600)['state'],'proche')
    self.assertEqual(m.summary(t-3601)['state'],'horizon')
    self.assertEqual(m.summary(t+1800)['state'],'proche')
    self.assertNotEqual(m.summary(t+1801)['state'],'proche')
 def test_dst(self):
    a=m.parse_schedule(b'<tr>Friday, March 19, 2027 08:30 AM Employment Situation</tr>','BLS',datetime(2027,3,1,tzinfo=m.NY),'test')
    self.assertEqual(datetime.fromtimestamp(a[0]['at'],m.PARIS).hour,13)
 def test_fed(self):
    a=m.parse_schedule(b'FOMC Meetings 2:00 p.m. FOMC Minutes Meeting of December 8-9 30 2:30 p.m. FOMC Press Conference 9 2:00 p.m. FOMC Meeting Two-day meeting, December 8 - 9 Press Conference 9 Statistical Releases','Fed',self.d,'test')
    self.assertEqual([x['key'] for x in a],['MIN','PRESS','FOMC'])
    self.assertEqual(datetime.fromtimestamp(a[0]['at'],m.PARIS).day,30)
 def test_empty(self):
    self.assertEqual(m.summary(self.d.timestamp())['state'],'partiel')
    with self.assertRaises(ValueError):m.parse_schedule(b'<html>access denied</html>','BEA',self.d,'test')
 def test_expiry(self):
    t=self.d.timestamp()
    m.CACHE['Fed','test']=(t,[m.event('Fed','MIN',self.d,'test')],False)
    self.assertEqual(m.summary(t)['events'][0]['quality'],'cache')
    self.assertNotIn('Fed',m.summary(t)['sources'])
 def test_rates(self):
    raw=b'observation_date,DGS2,DGS10\n2026-12-17,4.10,4.22\n2026-12-18,4,4.26'
    self.assertEqual(m.rates(raw,self.d.replace(day=20))['bp'],[-10,4])
    with self.assertRaises(ValueError):m.rates(raw,self.d.replace(day=28))
    with self.assertRaises(ValueError):m.rates(raw,self.d.replace(day=17))
