import unittest,tempfile,sqlite3
from pathlib import Path
from collecte import init,save,validate,Q,backup
class Test(unittest.TestCase):
    def setUp(self):
        self.b=dict(s='BTC',i='15m',t=0,T=Q-1,v='10')
        self.m=(Q-1000,.00001,120)
    def test_ok(self):
        status,info=validate(Q,[4,6],self.m,self.b)
        self.assertEqual((status,info['buy']),('ok',.6))
    def test_stale(self):
        self.assertNotEqual(validate(Q,[4,6],(Q-20000,0,1),self.b)[0],'ok')
    def test_gap(self):
        self.assertNotEqual(validate(Q,[4,5],self.m,self.b)[0],'ok')
    def test_duplicate_volume(self):
        self.assertNotEqual(validate(Q,[4,7],self.m,self.b)[0],'ok')
    def test_badtime(self):
        self.assertNotEqual(validate(Q,[4,6],self.m,dict(self.b,t=1))[0],'ok')
    def test_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'test.db'
            db=init(p)
            save(db,Q,'ok',{})
            db.close()
            db=init(p)
            save(db,Q,'partiel',{})
            save(db,3*Q,'ok',{})
            backup(db,Path(tmp)/'copie.db')
            db.close()
            copy=sqlite3.connect(Path(tmp)/'copie.db')
            self.assertEqual(list(copy.execute('select etat from flux order by fin')),[('ok',),('absence',),('ok',)])
            copy.close()
