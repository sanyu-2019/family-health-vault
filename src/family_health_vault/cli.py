"""No networking, no model calls. All vault access is explicit."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import stat
import sqlite3
import sys
import tempfile
import uuid
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
 id TEXT PRIMARY KEY, member TEXT NOT NULL, event_date TEXT NOT NULL,
 category TEXT NOT NULL, hospital TEXT NOT NULL, original_name TEXT NOT NULL,
 relative_path TEXT NOT NULL UNIQUE, sha256 TEXT NOT NULL, byte_size INTEGER NOT NULL,
 ocr_text TEXT NOT NULL DEFAULT '', review_status TEXT NOT NULL DEFAULT 'pending',
 created_at TEXT NOT NULL, UNIQUE(member, sha256));
CREATE TABLE IF NOT EXISTS audit (
 id INTEGER PRIMARY KEY, time TEXT NOT NULL, action TEXT NOT NULL, record_id TEXT);
"""
CATEGORIES = ('体检', '门诊', '住院', '影像', '检验', '处方', '其他')
EXTENSIONS = {'.jpg','.jpeg','.png','.heic','.heif','.tif','.tiff','.webp','.pdf','.dcm'}
MAX_TEXT = 2_000_000


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def private_directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or not path.is_dir():
        raise ValueError('档案目录必须为真实目录')
    if os.name == 'posix' and path.stat().st_mode & 0o077:
        raise ValueError(f'目录权限过宽，请先 chmod 700: {path}')


def vault_path(raw):
    p = Path(raw).expanduser().absolute()
    try:
        resolved = p.resolve()
    except RuntimeError as exc:
        raise ValueError('路径存在链接环') from exc
    if p != resolved:
        raise ValueError('请使用真实绝对路径，不使用符号链接或 ..')
    if any((parent / '.git').exists() for parent in (p, *p.parents)):
        raise ValueError('私人档案不得位于 Git 仓库内')
    return p


def check_file(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f'不是普通文件: {path}')
    if os.name == 'posix' and path.stat().st_mode & 0o077:
        raise ValueError(f'档案文件权限过宽: {path}')


def initialize(root):
    private_directory(root)
    private_directory(root / 'objects')
    db = root / 'index.sqlite3'
    if db.exists() or db.is_symlink():
        raise ValueError('档案库已存在，不覆盖')
    fd = os.open(db, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    with connect(root) as con:
        con.executescript(SCHEMA)
        con.execute('PRAGMA user_version=1')
        audit(con, 'init')


@contextmanager
def connect(root):
    if not root.is_dir():
        raise ValueError('档案库不存在，请先 init')
    private_directory(root)
    private_directory(root / 'objects')
    db = root / 'index.sqlite3'
    check_file(db)
    for suffix in ('-journal', '-wal', '-shm'):
        sidecar = root / (db.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            check_file(sidecar)
    con = sqlite3.connect(str(db), timeout=15)
    con.execute("PRAGMA trusted_schema=OFF")
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def audit(con, action, rid=None):
    con.execute('INSERT INTO audit(time, action, record_id) VALUES (?,?,?)', (now(),action,rid))


def date_value(value):
    return dt.date.fromisoformat(value).isoformat()


@contextmanager
def input_file(path):
    p = Path(path).expanduser().absolute()
    if not p.is_file() or p.resolve(strict=True) != p:
        raise ValueError('输入必须是无符号链接的普通文件')
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('拒绝特殊文件或硬链接')
        yield stream


def text_from(path):
    if path is None:
        return ''
    with input_file(path) as f:
        b = f.read(MAX_TEXT + 1)
    if len(b) > MAX_TEXT:
        raise ValueError('OCR 文本超过 2 MB')
    return b.decode('utf-8')


def copy_and_hash(source, dest):
    h = hashlib.sha256()
    size = 0
    with input_file(source) as src, dest.open('wb') as out:
        while chunk := src.read(1024 * 1024):
            h.update(chunk)
            size += len(chunk)
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())
    return h.hexdigest(), size


def ingest(root, args):
    source = Path(args.file).expanduser()
    if source.is_symlink() or not source.is_file() or source.suffix.lower() not in EXTENSIONS:
        raise ValueError('仅接收普通图片、PDF、DICOM 文件，不接收符号链接')
    member = args.member.strip()
    if not member or len(member) > 80:
        raise ValueError('成员代号不能为空或超过80字符')
    event_date = date_value(args.date)
    ocr = text_from(args.ocr_text)
    rid = uuid.uuid4().hex
    rel = 'objects/' + rid + source.suffix.lower()
    dest = root / rel
    fd, tempname = tempfile.mkstemp(prefix='.ingest-', dir=root / 'objects')
    os.close(fd)
    temp = Path(tempname)
    moved = False
    try:
        digest, size = copy_and_hash(source, temp)
        with connect(root) as con:
            con.execute('BEGIN IMMEDIATE')
            existing = con.execute('SELECT id FROM records WHERE member=? AND sha256=?',(member,digest)).fetchone()
            if existing:
                return {'status':'duplicate','id':existing['id']}
            os.replace(temp, dest)
            moved = True
            con.execute('INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', (rid,member,event_date,args.category,args.hospital,source.name,rel,digest,size,ocr,'pending',now()))
            audit(con,'import',rid)
        return {'status':'imported','id':rid,'sha256':digest,'review_status':'pending'}
    except BaseException:
        if moved:
            # If commit completed before interruption, retain referenced original.
            with connect(root) as con:
                found = con.execute('SELECT 1 FROM records WHERE id=?',(rid,)).fetchone()
            if not found:
                dest.unlink(missing_ok=True)
        raise
    finally:
        temp.unlink(missing_ok=True)


def lookup(root, args):
    # Substring search supports Chinese without external tokenizer; suitable for small vaults.
    fields = "id, member, event_date, category, hospital, original_name, review_status"
    conditions = ['member=?']
    params = [args.member]
    for term in args.query.split():
        conditions.append("instr(lower(category || ' ' || hospital || ' ' || original_name || ' ' || ocr_text), lower(?)) > 0")
        params.append(term)
    if args.date:
        conditions.append('event_date=?')
        params.append(date_value(args.date))
    with connect(root) as con:
        rows = con.execute(f'SELECT {fields} FROM records WHERE ' + ' AND '.join(conditions) + ' ORDER BY event_date DESC, id LIMIT ?', (*params,args.limit)).fetchall()
        audit(con,'search')
        return [dict(row) for row in rows]


def get_record(con, member, rid):
    row = con.execute('SELECT * FROM records WHERE member=? AND id=?',(member,rid)).fetchone()
    if row is None:
        raise ValueError('指定成员下未找到该记录')
    return dict(row)


def review(root, args):
    with connect(root) as con:
        con.execute('BEGIN IMMEDIATE')
        row = get_record(con,args.member,args.id)
        if args.ocr_text and row['review_status'] == 'reviewed':
            raise ValueError('不能覆盖已审核记录')
        if args.ocr_text:
            con.execute('UPDATE records SET ocr_text=?, review_status=? WHERE id=?',(text_from(args.ocr_text),'reviewed',args.id))
        else:
            con.execute('UPDATE records SET review_status=? WHERE id=?',('reviewed',args.id))
        audit(con,'manual_review',args.id)
    return {'id':args.id,'review_status':'reviewed'}


def show(root,args):
    with connect(root) as con:
        row = get_record(con,args.member,args.id)
        audit(con,'show',args.id)
    return row


def export_record(root,args):
    # Explicit, single member + single record. No network. Original requires separate user selection.
    output = vault_path(args.output)
    if output.resolve().is_relative_to(root):
        raise ValueError('导出路径必须位于档案库之外')
    private_directory(output.parent)
    with connect(root) as con:
        row = get_record(con,args.member,args.id)
        if row['review_status'] != 'reviewed':
            raise ValueError('记录尚未人工审核，禁止导出供 AI 使用')
        payload = {k:row[k] for k in ('id','member','event_date','category','hospital','sha256','ocr_text','review_status')}
        payload['warning'] = '人工审核不等于临床验证；原始 OCR 可能含个人信息，发送外部模型前请人工脱敏。'
        fd = os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(payload,f,ensure_ascii=False,indent=2)
        audit(con,'export',args.id)
    return {'status':'exported','path':str(output),'network':'none'}


def verify(root):
    problems = []
    with connect(root) as con:
        rows = con.execute('SELECT id,relative_path,sha256,byte_size FROM records').fetchall()
        expected = set()
        for row in rows:
            expected.add(row['relative_path'])
            p = root / row['relative_path']
            try:
                if p.parent != root / 'objects':
                    raise ValueError('invalid path')
                check_file(p)
                with input_file(p) as f:
                    h = hashlib.sha256()
                    while chunk := f.read(1024*1024):
                        h.update(chunk)
                if h.hexdigest() != row['sha256'] or p.stat().st_size != row['byte_size']:
                    problems.append({'id':row['id'],'issue':'checksum mismatch'})
            except (OSError,ValueError):
                problems.append({'id':row['id'],'issue':'missing or unsafe file'})
        for p in (root/'objects').iterdir():
            if str(p.relative_to(root)) not in expected:
                problems.append({'file':p.name,'issue':'unindexed object; inspect manually'})
        audit(con,'verify')
    return {'checked':len(rows),'problems':problems}


def parser():
    p = argparse.ArgumentParser(description='本地家庭健康档案；不会联网或调用 AI。')
    p.add_argument('--vault',required=True,help='独立档案库路径，建议使用加密卷')
    sub = p.add_subparsers(dest='command',required=True)
    sub.add_parser('init')
    a = sub.add_parser('import'); a.add_argument('file'); a.add_argument('--member',required=True); a.add_argument('--date',required=True); a.add_argument('--category',choices=CATEGORIES,required=True); a.add_argument('--hospital',default=''); a.add_argument('--ocr-text')
    a = sub.add_parser('search'); a.add_argument('--member',required=True); a.add_argument('--query',default=''); a.add_argument('--date'); a.add_argument('--limit',type=int,choices=range(1,501),default=100,metavar='1..500')
    for name in ('show','review','export'):
        a = sub.add_parser(name); a.add_argument('--member',required=True); a.add_argument('--id',required=True)
        if name == 'review': a.add_argument('--ocr-text')
        if name == 'export': a.add_argument('--output',required=True)
    sub.add_parser('verify')
    return p


def main(argv=None):
    os.umask(0o077)
    args = parser().parse_args(argv)
    try:
        root = vault_path(args.vault)
        if args.command == 'init':
            initialize(root); result = {'status':'initialized','path':str(root)}
        elif args.command == 'import':
            # Do not write before checking initialized vault.
            with connect(root): pass
            result = ingest(root,args)
        elif args.command == 'search': result = lookup(root,args)
        elif args.command == 'review': result = review(root,args)
        elif args.command == 'show': result = show(root,args)
        elif args.command == 'export': result = export_record(root,args)
        else: result = verify(root)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 2 if args.command == 'verify' and result['problems'] else 0
    except (ValueError,OSError,sqlite3.Error) as e:
        print(f'错误: {e}',file=sys.stderr)
        return 1
