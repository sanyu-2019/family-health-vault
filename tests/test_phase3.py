import datetime as dt
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from family_health_vault import cli,phase2,phase3,health_web

class HealthTests(unittest.TestCase):
    def setUp(self):
        os.umask(0o077)
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve();self.root=self.base/'vault'
        cli.initialize(self.root);phase3.migrate(self.root)
        p=self.base/'fake.jpg';p.write_bytes(b'FICTIONAL TEST ONLY')
        self.rid=cli.ingest(self.root,SimpleNamespace(file=str(p),member='P01',date='2026-01-01',category='体检',hospital='虚构',ocr_text=None))['id']
    def test_inventory(self):
        d=dict(member='P01',name='虚构药盒',quantity='2',unit='盒',expiry='2026-01-01')
        rid=phase3.medicine_save(self.root,d)['id']
        self.assertEqual(phase3.medicine_list(self.root,'P01','2026-01-02')[0]['expiry_status'],'past')
        self.assertEqual(phase3.medicine_list(self.root,'P02','2026-01-02'),[])
        with self.assertRaises(ValueError):phase3.medicine_save(self.root,{**d,'member':'P02','id':rid})
        with self.assertRaises(ValueError):phase3.medicine_save(self.root,{**d,'quantity':-1})
        phase3.medicine_save(self.root,{**d,'id':rid,'quantity':0})
        phase3.archive(self.root,'medicines',dict(member='P01',id=rid))
        self.assertEqual(phase3.medicine_list(self.root,'P01','2026-01-02'),[])
    def test_reminders(self):
        d=dict(member='P01',kind='medication',title='虚构提醒',instruction='测试',start_date='2026-01-01',at_time='08:30',recurrence='daily',end_date='2026-01-03',confirmed=True,source_id=self.rid)
        rid=phase3.reminder_add(self.root,d)['id']
        self.assertEqual(phase3.reminder_list(self.root,'P01','2026-01-04'),[])
        self.assertEqual(phase3.reminder_list(self.root,'P02','2026-01-02'),[])
        with self.assertRaises(ValueError):phase3.reminder_add(self.root,{**d,'confirmed':False})
        with self.assertRaises(ValueError):phase3.reminder_add(self.root,{**d,'member':'P02'})
        action=dict(member='P01',id=rid,day='2026-01-02',state='acknowledged')
        with self.assertRaises(ValueError):phase3.reminder_action(self.root,action,today='2026-01-01')
        phase3.reminder_action(self.root,action,today='2026-01-02')
        self.assertEqual(phase3.reminder_list(self.root,'P01','2026-01-02')[0]['state'],'acknowledged')
        self.assertEqual(phase3.reminder_list(self.root,'P01','2026-01-03')[0]['state'],'pending')
        phase3.archive(self.root,'reminders',dict(member='P01',id=rid))
        self.assertEqual(phase3.plans(self.root,'P01'),[])
    def test_grants(self):
        tick=[0];g=phase3.Grants(lambda:tick[0])
        d=dict(member='P01',ids=[self.rid],note='虚构问题',confirmed=True)
        with self.assertRaises(ValueError):g.issue(self.root,d)
        phase2.save_review(self.root,'P01',self.rid,'SECRET OCR FIXTURE')
        v=g.issue(self.root,d)
        self.assertNotIn('SECRET',json.dumps(v['preview']))
        self.assertNotIn(self.rid,json.dumps(v['preview']))
        self.assertNotIn('P01',json.dumps(v['preview']))
        ticket=dict(member='P01',grant=v['grant'])
        self.assertEqual(g.redeem(self.root,ticket),v['preview'])
        with self.assertRaises(ValueError):g.redeem(self.root,ticket)
        v=g.issue(self.root,d);tick[0]=121
        with self.assertRaises(ValueError):g.redeem(self.root,dict(member='P01',grant=v['grant']))
        v=g.issue(self.root,d);ticket['grant']=v['grant'];g.revoke(self.root,ticket)
        with self.assertRaises(ValueError):g.redeem(self.root,ticket)
        with self.assertRaises(ValueError):g.issue(self.root,{**d,'member':'P02'})
    def test_grant_rechecks_review(self):
        phase2.save_review(self.root,'P01',self.rid,'fixture')
        g=phase3.Grants()
        ticket=g.issue(self.root,dict(member='P01',ids=[self.rid],confirmed=True))['grant']
        with cli.connect(self.root) as con:con.execute("UPDATE records SET review_status='pending' WHERE id=?",(self.rid,))
        with self.assertRaises(ValueError):g.redeem(self.root,dict(member='P01',grant=ticket))
    def test_snapshot_retains_phase3(self):
        phase3.medicine_save(self.root,dict(member='P01',name='虚构',quantity=2,unit='盒'))
        dest=self.base/'snapshot'
        phase2.snapshot(self.root,dest)
        self.assertEqual(phase3.medicine_list(dest,'P01','2026-01-01')[0]['quantity'],2)
    def test_http(self):
        s=health_web.make_server(self.root,0)
        t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        self.addCleanup(s.server_close);self.addCleanup(t.join,2);self.addCleanup(s.shutdown)
        def request(method,path,headers=None,body=None):
            c=http.client.HTTPConnection('127.0.0.1',s.server_port,timeout=3)
            try:
                c.request(method,path,body=body,headers=headers or {})
                r=c.getresponse();return r.status,r.read()
            finally:c.close()
        auth={'X-FHV-Token':s.token}
        post={**auth,'Origin':'http://'+s.host,'Content-Type':'application/json'}
        self.assertEqual(request('GET','/health')[0],200)
        self.assertEqual(request('GET','/health-api/ping')[0],403)
        self.assertEqual(request('GET','/health-api/ping',{**auth,'Host':'evil.test'})[0],403)
        self.assertEqual(request('GET','/health-api/ping',auth)[0],200)
        d=dict(member='P01',name='fixture',quantity=1,unit='box')
        self.assertEqual(request('POST','/health-api/medsave',auth,json.dumps(d))[0],403)
        self.assertEqual(request('POST','/health-api/medsave',post,json.dumps(d))[0],200)
        self.assertEqual(request('GET','/api/members',auth)[0],200)
        self.assertEqual(json.loads(request('GET','/health-api/medicines?member=P02',auth)[1]),[])
