import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from family_health_vault import cli, phase2, web

class Phase2Tests(unittest.TestCase):
    def setUp(self):
        os.umask(0o077)
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve()
        self.root=self.base/'vault'
        cli.initialize(self.root)
        self.src=self.base/'synthetic.jpg'
        self.src.write_bytes(b'FICTIONAL TEST ONLY')
        self.rid=cli.ingest(self.root,SimpleNamespace(file=str(self.src),member='P01',date='2026-01-01',category='体检',hospital='虚构',ocr_text=None))['id']
    def test_metrics_and_scope(self):
        data=dict(item='测试',value='1.25',unit='U',reference_range='1-2',source_excerpt='虚构 1.25 U',page=1,confirmed=True)
        with self.assertRaises(ValueError): phase2.measurement(self.root,'P01',self.rid,data)
        phase2.save_review(self.root,'P01',self.rid,'虚构报告')
        mid=phase2.measurement(self.root,'P01',self.rid,data)['id']
        self.assertEqual(len(phase2.trend(self.root,'P01','测试','U')),1)
        self.assertEqual(phase2.trend(self.root,'P02','测试','U'),[])
        self.assertEqual(phase2.trend(self.root,'P01','测试','mg'),[])
        with self.assertRaises(ValueError): phase2.withdraw(self.root,'P02',mid)
        phase2.withdraw(self.root,'P01',mid)
        self.assertEqual(phase2.trend(self.root,'P01','测试','U'),[])
    def test_snapshot_restore(self):
        dest=self.base/'snapshot'; restored=self.base/'restored'
        self.assertEqual(phase2.snapshot(self.root,dest)['records'],1)
        self.assertEqual(phase2.snapshot(dest,restored)['records'],1)
        self.assertEqual(phase2.original(restored,'P01',self.rid).read_bytes(),self.src.read_bytes())
        with self.assertRaises(ValueError): phase2.snapshot(self.root,dest)
    def test_corrupt_snapshot_rejected(self):
        phase2.original(self.root,'P01',self.rid).write_bytes(b'bad')
        dest=self.base/'bad'
        with self.assertRaises(ValueError): phase2.snapshot(self.root,dest)
        self.assertFalse(dest.exists())
    def test_http(self):
        server=web.make_server(self.root,0)
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        self.addCleanup(server.server_close)
        self.addCleanup(t.join,2)
        self.addCleanup(server.shutdown)
        def request(method,path,headers=None,body=None):
            c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3)
            try:
                c.request(method,path,body=body,headers=headers or {})
                r=c.getresponse();return r.status,r.read()
            finally:c.close()
        auth={'X-FHV-Token':server.token}
        post={**auth,'Origin':'http://'+server.host,'Content-Type':'application/json'}
        self.assertEqual(request('GET','/api/members')[0],403)
        self.assertEqual(request('GET','/api/members',{**auth,'Host':'evil.example'})[0],403)
        self.assertEqual(request('GET','/api/members',auth)[0],200)
        self.assertEqual(request('POST','/api/review',auth,'{}')[0],403)
        self.assertEqual(request('GET','/api/original?member=P02&id='+self.rid,auth)[0],400)
        self.assertEqual(request('GET','/api/original?member=P01&id='+self.rid,auth)[1],self.src.read_bytes())
        upload={**post,'Content-Type':'application/octet-stream'}
        q='/api/import?member=P01&date=2026-01-02&category=%E4%BD%93%E6%A3%80&name=test.jpg'
        self.assertEqual(json.loads(request('POST',q,upload,b'new fictional')[1])['status'],'imported')
        self.assertEqual(json.loads(request('POST',q,upload,b'new fictional')[1])['status'],'duplicate')
        self.assertEqual(request('POST',q.replace('test.jpg','..%2Ftest.jpg'),upload,b'bad')[0],400)
        self.assertEqual(request('POST','/api/review',post,json.dumps(dict(member='P01',id=self.rid,text='fictional')))[0],200)
