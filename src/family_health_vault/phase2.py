"""Local-only phase 2 operations. No cloud API or model calls."""
import argparse
import re
import hashlib
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import uuid

from . import cli

METRICS = """
CREATE TABLE IF NOT EXISTS measurements (
 id TEXT PRIMARY KEY, record_id TEXT NOT NULL REFERENCES records(id),
 item TEXT NOT NULL, value TEXT NOT NULL, unit TEXT NOT NULL,
 reference_range TEXT NOT NULL, page INTEGER NOT NULL CHECK(page>0),
 source_excerpt TEXT NOT NULL, created_at TEXT NOT NULL,
 withdrawn INTEGER NOT NULL DEFAULT 0);
"""
IMAGES = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.tif', '.tiff', '.webp'}
MAX_FILE = 64 * 1024 * 1024

def migrate(root):
    with cli.connect(root) as con:
        con.execute(METRICS)

def members(root):
    with cli.connect(root) as con:
        return [r[0] for r in con.execute('SELECT DISTINCT member FROM records ORDER BY member')]

def records(root, member, query='', date=None):
    if not member.strip():
        raise ValueError('必须指定成员')
    return cli.lookup(root, SimpleNamespace(member=member, query=query, date=date, limit=500))

# Strict single-line candidates. Never infer units, decimals or missing values.
LINE = re.compile(
    r'(?P<item>[一-鿿A-Za-z]{2,40})\s*[:：]?\s*'
    r'(?P<value>[+-]?\d{1,12}(?:\.\d{1,10})?)\s*'
    r'(?P<unit>mmol/L|mg/dL|g/L|mg/L|U/L|μmol/L|%)'
    r'(?:\s+(?P<reference_range>\d+(?:\.\d+)?\s*[-~～–]\s*\d+(?:\.\d+)?))?'
)


def candidates(text):
    rows = []
    for page, block in enumerate(text.split('\f'), 1):
        for line in block.splitlines():
            if len(line) > 250:
                continue
            match = LINE.fullmatch(line.strip())
            if match:
                rows.append(dict(match.groupdict(''), page=page, source_excerpt=line.strip()))
                if len(rows) == 500:
                    return rows
    return rows


def object_path(root, row):
    rid = row['id']
    suffix = Path(row['relative_path']).suffix
    if (not re.fullmatch('[a-f0-9]{32}', rid) or suffix not in cli.EXTENSIONS
            or row['relative_path'] != f'objects/{rid}{suffix}'):
        raise ValueError('非法档案路径')
    path = root / row['relative_path']
    cli.check_file(path)
    return path


def original(root, member, rid):
    with cli.connect(root) as con:
        row = cli.get_record(con, member, rid)
        path = object_path(root, row)
        digest = hashlib.sha256()
        with cli.input_file(path) as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() != row['sha256'] or path.stat().st_size != row['byte_size']:
            raise ValueError('原件校验失败')
        cli.audit(con, 'preview', rid)
    return path

def run_ocr(root, member, rid, script):
    if sys.platform != 'darwin' or script is None:
        raise ValueError('请在 macOS 启动时显式配置本地 Vision 脚本')
    path = original(root, member, rid)
    if path.suffix.lower() not in IMAGES | {'.pdf'} or path.stat().st_size > MAX_FILE:
        raise ValueError('仅支持不超过 64 MiB 的图片和 PDF')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        output = Path(tmp) / 'ocr.txt'
        with output.open('wb') as out:
            result = subprocess.run(['/usr/bin/swift', str(script), str(path)],
                                    stdout=out, stderr=subprocess.DEVNULL,
                                    timeout=240, check=False)
        if result.returncode:
            raise ValueError('本地 OCR 失败；原件保留')
        text = cli.text_from(output)
        if not text.strip():
            raise ValueError('未识别到文字；请人工录入')
    with cli.connect(root) as con:
        con.execute('BEGIN IMMEDIATE')
        if cli.get_record(con, member, rid)['review_status'] == 'reviewed':
            raise ValueError('已审核原文受保护')
        con.execute("UPDATE records SET ocr_text=?,review_status='pending' WHERE id=?", (text,rid))
        cli.audit(con,'local_ocr',rid)
    return {'status':'pending','text':text,'candidates':candidates(text)}

def save_review(root, member, rid, text):
    if not isinstance(text,str) or len(text.encode('utf-8')) > cli.MAX_TEXT:
        raise ValueError('文字超限')
    with cli.connect(root) as con:
        con.execute('BEGIN IMMEDIATE')
        row = cli.get_record(con,member,rid)
        if row['review_status']=='reviewed' and row['ocr_text']!=text:
            raise ValueError('不能覆盖已审核记录')
        con.execute("UPDATE records SET ocr_text=?,review_status='reviewed' WHERE id=?", (text,rid))
        cli.audit(con,'manual_review',rid)
    return {'status':'reviewed'}

def measurement(root, member, rid, data):
    migrate(root)
    fields = {}
    for key in ('item','value','unit','reference_range','source_excerpt'):
        val = data.get(key,'')
        if not isinstance(val,str) or len(val)>1000:
            raise ValueError('无效指标字段')
        fields[key] = val.strip()
    if not all(fields[k] for k in ('item','value','unit','source_excerpt')):
        raise ValueError('指标、数值、单位及原文必填')
    try:
        if not re.fullmatch(r'[+-]?[0-9]{1,16}(?:\.[0-9]{1,15})?', fields['value']):
            raise ValueError('非法数值')
        if not re.fullmatch('[1-9][0-9]{0,4}', str(data.get('page',''))):
            raise ValueError('非法页码')
        value = Decimal(fields['value'])
        if not value.is_finite() or abs(value)>Decimal('1e15'):
            raise ValueError('无效数值')
        page = int(data.get('page',''))
        if not 1 <= page <= 10000:
            raise ValueError('无效页码')
    except (InvalidOperation,TypeError,ValueError) as exc:
        raise ValueError('数值或页码无效') from exc
    if data.get('confirmed') is not True:
        raise ValueError('请人工核对原件')
    mid = uuid.uuid4().hex
    with cli.connect(root) as con:
        con.execute('BEGIN IMMEDIATE')
        row = cli.get_record(con,member,rid)
        if row['review_status']!='reviewed':
            raise ValueError('请先审核原报告')
        con.execute('INSERT INTO measurements VALUES (?,?,?,?,?,?,?,?,?,0)',
                    (mid,rid,fields['item'],fields['value'],fields['unit'],
                     fields['reference_range'],page,fields['source_excerpt'],cli.now()))
        cli.audit(con,'measurement_review',rid)
    return {'id':mid}

def withdraw(root, member, mid):
    migrate(root)
    with cli.connect(root) as con:
        row=con.execute('SELECT m.record_id FROM measurements m JOIN records r ON r.id=m.record_id WHERE m.id=? AND r.member=? AND m.withdrawn=0',(mid,member)).fetchone()
        if not row:
            raise ValueError('未找到有效指标')
        con.execute('UPDATE measurements SET withdrawn=1 WHERE id=?',(mid,))
        cli.audit(con,'measurement_withdraw',row[0])
    return {'status':'withdrawn'}

def trend(root, member, item, unit):
    if not all(v.strip() for v in (member,item,unit)):
        raise ValueError('成员、指标和单位必填；不自动换算单位')
    migrate(root)
    with cli.connect(root) as con:
        result=con.execute("""SELECT m.id,m.record_id,m.item,m.value,m.unit,m.reference_range,
          m.page,m.source_excerpt,r.event_date,r.hospital
          FROM measurements m JOIN records r ON r.id=m.record_id
          WHERE r.member=? AND m.item=? AND m.unit=? AND m.withdrawn=0
          AND r.review_status='reviewed' ORDER BY r.event_date,m.created_at""",
          (member,item,unit)).fetchall()
        cli.audit(con,'trend')
    return [dict(row) for row in result]

def snapshot(root, destination):
    """Create a verified snapshot in a new private directory; never overwrite."""
    dest = cli.vault_path(destination)
    if dest.exists() or dest.is_relative_to(root) or root.is_relative_to(dest):
        raise ValueError('快照必须是独立的不存在目录')
    cli.private_directory(dest.parent)
    os.mkdir(dest,0o700)
    try:
        cli.private_directory(dest/'objects')
        with cli.connect(root) as lock:
            lock.execute('BEGIN IMMEDIATE')
            rows=lock.execute('SELECT id,relative_path FROM records').fetchall()
            fd=os.open(dest/'index.sqlite3',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
            source=sqlite3.connect(str(root/'index.sqlite3'))
            target=sqlite3.connect(str(dest/'index.sqlite3'))
            try:
                source.backup(target)
            finally:
                source.close()
                target.close()
            for row in rows:
                p=object_path(root,row)
                fd=os.open(dest/row['relative_path'],os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
                os.close(fd)
                cli.copy_and_hash(p,dest/row['relative_path'])
            cli.audit(lock,'snapshot')
        report=cli.verify(dest)
        if report['problems']:
            raise ValueError('快照完整性校验失败')
        with cli.connect(dest) as con:
            if con.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                raise ValueError('SQLite 完整性校验失败')
        return {'status':'verified','records':report['checked']}
    except BaseException:
        shutil.rmtree(dest)
        raise

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description='本地快照或网页管理')
    p.add_argument('--vault',required=True)
    s=p.add_subparsers(dest='command',required=True)
    w=s.add_parser('web'); w.add_argument('--port',type=int,default=8765); w.add_argument('--vision-script')
    b=s.add_parser('snapshot'); b.add_argument('destination')
    args=p.parse_args()
    root=cli.vault_path(args.vault)
    with cli.connect(root): pass
    if args.command=='snapshot':
        print(json.dumps(snapshot(root,args.destination),ensure_ascii=False))
    else:
        from .web import serve
        script=Path(args.vision_script).resolve(strict=True) if args.vision_script else None
        serve(root,args.port,script)

if __name__=='__main__':
    main()
