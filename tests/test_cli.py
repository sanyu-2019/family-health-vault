import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from family_health_vault.cli import main

class VaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base/'vault'
        self.src = self.base/'synthetic.jpg'
        self.src.write_bytes(b'SYNTHETIC TEST DATA, NOT A MEDICAL RECORD')
        self.ocr = self.base/'fake.txt'
        self.ocr.write_text('虚构报告 测试指标',encoding='utf-8')
        self.call('init')
    def call(self,*args,code=0,vault=None):
        out, err = io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            result = main(['--vault',str(vault or self.root),*map(str,args)])
        self.assertEqual(result,code,err.getvalue())
        return json.loads(out.getvalue()) if out.getvalue() else None
    def ingest(self,member='P01'):
        return self.call('import',self.src,'--member',member,'--date','2026-01-01','--category','体检','--ocr-text',self.ocr)
    def test_import_duplicate_and_member_scope(self):
        r=self.ingest(); self.assertEqual(self.ingest()['id'],r['id'])
        self.assertNotEqual(self.ingest('P02')['id'],r['id'])
        self.assertEqual(len(self.call('search','--member','P01','--query','测试指标')),1)
        self.assertEqual(self.call('search','--member','P03'),[])
        self.call('show','--member','P02','--id',r['id'],code=1)
        self.assertEqual(self.call('verify')['checked'],2)
    def test_export_requires_review_and_no_overwrite(self):
        r=self.ingest(); out=self.base/'export.json'
        self.call('export','--member','P01','--id',r['id'],'--output',out,code=1)
        self.call('review','--member','P01','--id',r['id'])
        self.call('export','--member','P01','--id',r['id'],'--output',out)
        self.assertIn('虚构',out.read_text())
        self.assertEqual(out.stat().st_mode & 0o777,0o600)
        self.call('export','--member','P01','--id',r['id'],'--output',out,code=1)
    def test_detect_tamper(self):
        self.ingest(); next((self.root/'objects').iterdir()).write_bytes(b'tampered')
        self.assertEqual(len(self.call('verify',code=2)['problems']),1)
    def test_git_rejected(self):
        repo=self.base/'repo'; repo.mkdir(); (repo/'.git').mkdir()
        self.call('init',vault=repo/'vault',code=1)
    def test_symlink_rejected(self):
        link=self.base/'symlink'; link.symlink_to(self.root,target_is_directory=True)
        self.call('verify',vault=link,code=1)
    def test_original_unchanged(self):
        original=self.src.read_bytes(); self.ingest(); self.assertEqual(self.src.read_bytes(),original)
    def test_permissions(self):
        self.assertEqual(self.root.stat().st_mode & 0o777,0o700)
        self.assertEqual((self.root/'index.sqlite3').stat().st_mode & 0o777,0o600)
        self.ingest(); self.assertEqual(next((self.root/'objects').iterdir()).stat().st_mode & 0o777,0o600)
    def test_invalid_date(self):
        self.call('import',self.src,'--member','P01','--date','2026-02-31','--category','体检',code=1)

    def test_indirect_inputs(self):
        link = self.base/'alias'
        link.symlink_to(self.base)
        for source, text in [(link/self.src.name, self.ocr), (self.src, link/self.ocr.name)]:
            self.call('import',source,'--member','P01','--date','2026-01-01',
                      '--category','其他','--ocr-text',text,code=1)
        self.assertEqual(self.call('verify')['checked'],0)

    def test_sidecar_link(self):
        (self.root/'index.sqlite3-wal').symlink_to(self.ocr)
        self.call('verify',code=1)

    def test_hardlinked_object(self):
        self.ingest()
        os.link(next((self.root/'objects').iterdir()), self.base/'linked')
        self.call('verify',code=2)

    def test_export_through_parent_link(self):
        rid = self.ingest()['id']
        self.call('review','--member','P01','--id',rid)
        alias = self.base/'alias'
        alias.symlink_to(self.base)
        self.call('export','--member','P01','--id',rid,'--output',alias/'sub'/'x.json',code=1)
        self.assertFalse((self.base/'sub').exists())
