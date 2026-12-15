"""Local family medicine inventory, user-entered reminders and selective exports."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import secrets
import time
import uuid
from . import cli, phase2

SCHEMA = """
CREATE TABLE IF NOT EXISTS medicines (
 id TEXT PRIMARY KEY, member TEXT NOT NULL, name TEXT NOT NULL,
 quantity INTEGER NOT NULL CHECK(quantity>=0), unit TEXT NOT NULL,
 expiry TEXT NOT NULL, note TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS reminders (
 id TEXT PRIMARY KEY, member TEXT NOT NULL, kind TEXT NOT NULL,
 title TEXT NOT NULL, instruction TEXT NOT NULL, start_date TEXT NOT NULL,
 at_time TEXT NOT NULL, end_date TEXT NOT NULL, recurrence TEXT NOT NULL,
 source_id TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS reminder_actions (
 reminder_id TEXT NOT NULL REFERENCES reminders(id), occurrence TEXT NOT NULL,
 state TEXT NOT NULL, recorded_at TEXT NOT NULL,
 PRIMARY KEY(reminder_id,occurrence));
"""
def migrate(root):
    phase2.migrate(root)
    with cli.connect(root) as con:
        con.executescript(SCHEMA)

def field(data,key,limit=200,required=True):
    val=data.get(key,'')
    if not isinstance(val,str) or len(val)>limit or '\x00' in val:
        raise ValueError('无效字段')
    val=val.strip()
    if required and not val: raise ValueError('必填字段为空')
    return val

def member(data):
    return field(data,'member',80)

def date(value):
    return dt.date.fromisoformat(value).isoformat()

def amount(value):
    if isinstance(value,bool) or not isinstance(value,(int,str)):
        raise ValueError('库存必须为非负整数')
    n=int(value)
    if not 0<=n<=1000000: raise ValueError('库存数量超限')
    return n

def medicine_save(root,data):
    m=member(data)
    name=field(data,'name')
    unit=field(data,'unit',40)
    qty=amount(data.get('quantity'))
    exp=field(data,'expiry',10,False)
    if exp: exp=date(exp)
    note=field(data,'note',1000,False)
    rid=field(data,'id',32,False)
    with cli.connect(root) as con:
        if rid:
            changed=con.execute('UPDATE medicines SET name=?,quantity=?,unit=?,expiry=?,note=? WHERE id=? AND member=? AND active=1',(name,qty,unit,exp,note,rid,m)).rowcount
            if changed!=1: raise ValueError('未找到该成员药品')
        else:
            rid=uuid.uuid4().hex
            con.execute('INSERT INTO medicines VALUES (?,?,?,?,?,?,?,1)',(rid,m,name,qty,unit,exp,note))
        cli.audit(con,'medicine_save',rid)
    return {'id':rid}

def medicine_list(root,m,as_of):
    m=member({'member':m}); today=dt.date.fromisoformat(as_of)
    with cli.connect(root) as con:
        rows=[dict(r) for r in con.execute('SELECT * FROM medicines WHERE member=? AND active=1 ORDER BY expiry,name',(m,))]
        cli.audit(con,'medicine_list')
    for row in rows:
        days=(dt.date.fromisoformat(row['expiry'])-today).days if row['expiry'] else None
        row['days_to_expiry']=days
        row['expiry_status']='unknown' if days is None else 'past' if days<0 else 'within_30_days' if days<=30 else 'later'
    return rows

def archive(root,table,data):
    if table not in ('medicines','reminders'): raise ValueError('无效类型')
    m=member(data); rid=field(data,'id',32)
    with cli.connect(root) as con:
        if con.execute('UPDATE '+table+' SET active=0 WHERE member=? AND id=? AND active=1',(m,rid)).rowcount!=1:
            raise ValueError('未找到记录')
        cli.audit(con,table+'_archive',rid)
    return {'status':'archived'}

def reminder_add(root,data):
    m=member(data); kind=field(data,'kind',20); title=field(data,'title')
    instruction=field(data,'instruction',1000,False)
    start=date(field(data,'start_date',10))
    at=field(data,'at_time',5)
    if len(at)!=5 or dt.time.fromisoformat(at).strftime('%H:%M')!=at: raise ValueError('时间格式 HH:MM')
    rec=field(data,'recurrence',10)
    if kind not in ('medication','followup','appointment') or rec not in ('once','daily'):
        raise ValueError('无效提醒类型')
    end=date(field(data,'end_date',10)) if rec=='daily' else start
    if end<start or (dt.date.fromisoformat(end)-dt.date.fromisoformat(start)).days>366:
        raise ValueError('每日提醒须有明确截止日期，最长一年')
    if data.get('confirmed') is not True:
        raise ValueError('必须确认提醒是人工录入的计划')
    source=field(data,'source_id',32,False)
    rid=uuid.uuid4().hex
    with cli.connect(root) as con:
        if source: cli.get_record(con,m,source)
        con.execute('INSERT INTO reminders VALUES (?,?,?,?,?,?,?,?,?,?,1)',(rid,m,kind,title,instruction,start,at,end,rec,source))
        cli.audit(con,'reminder_add',rid)
    return {'id':rid}

def reminder_list(root,m,day):
    m=member({'member':m}); day=date(day)
    with cli.connect(root) as con:
        rows=con.execute("""SELECT r.*,COALESCE(a.state,'pending') AS state
          FROM reminders r LEFT JOIN reminder_actions a
          ON a.reminder_id=r.id AND a.occurrence=?
          WHERE r.member=? AND r.active=1 AND r.start_date<=? AND r.end_date>=?
          ORDER BY r.at_time,r.id""",(day,m,day,day))
        result=[dict(row) for row in rows]
        cli.audit(con,'reminder_list')
    return result

def reminder_action(root,data,today=None):
    m=member(data); rid=field(data,'id',32); day=date(field(data,'day',10)); state=field(data,'state',20)
    # Acknowledging a reminder is not proof of taking medication.
    if state not in ('acknowledged','skipped','pending'): raise ValueError('无效状态')
    if day>(today or dt.date.today().isoformat()): raise ValueError('不能提前标记未来提醒')
    with cli.connect(root) as con:
        r=con.execute('SELECT * FROM reminders WHERE id=? AND member=? AND active=1',(rid,m)).fetchone()
        if not r or not r['start_date']<=day<=r['end_date']: raise ValueError('未找到该日提醒')
        con.execute('INSERT INTO reminder_actions VALUES (?,?,?,?) ON CONFLICT(reminder_id,occurrence) DO UPDATE SET state=excluded.state,recorded_at=excluded.recorded_at',(rid,day,state,cli.now()))
        cli.audit(con,'reminder_'+state,rid)
    return {'status':state}

def plans(root,m):
    m=member({'member':m})
    with cli.connect(root) as con:
        result=[dict(x) for x in con.execute('SELECT * FROM reminders WHERE member=? AND active=1 ORDER BY start_date,at_time',(m,))]
        cli.audit(con,'reminder_plans')
    return result

def visit_preview(root,data):
    """Only explicit reviewed record IDs; no OCR or original files in the result."""
    m=member(data)
    ids=data.get('ids')
    if not isinstance(ids,list) or not 1<=len(ids)<=30 or len(set(ids))!=len(ids) or not all(isinstance(x,str) and len(x)==32 for x in ids):
        raise ValueError('请选择1至30份已审核记录')
    note=field(data,'note',4000,False)
    rows=[]
    with cli.connect(root) as con:
        for i,rid in enumerate(ids,1):
            row=cli.get_record(con,m,rid)
            if row['review_status']!='reviewed': raise ValueError('未审核记录不得加入导出')
            rows.append({'source':f'R{i:02d}','date':row['event_date'],'category':row['category']})
        cli.audit(con,'visit_preview')
    return {'format':'fhv-visit-v1','records':rows,'user_note':note,
            'warning':'人工整理资料，不代表临床验证；未包含原件或OCR全文。请检查手写备注及日期是否仍含个人信息。'}

class Grants:
    """In-memory single-use export authorization, not an OS sandbox."""
    def __init__(self,clock=time.monotonic):
        self.clock=clock
        self.pending={}
    def _clean(self):
        now=self.clock()
        self.pending={k:v for k,v in self.pending.items() if v[0]>now}
    def issue(self,root,data):
        if data.get('confirmed') is not True: raise ValueError('必须确认授权本次导出')
        self._clean()
        if len(self.pending)>=20: raise ValueError('待使用授权过多')
        payload=visit_preview(root,data)
        token=secrets.token_urlsafe(32)
        self.pending[token]=(self.clock()+120,member(data),list(data['ids']),payload)
        return {'grant':token,'expires_in':120,'preview':payload}
    def redeem(self,root,data):
        self._clean()
        token=field(data,'grant',128)
        grant=self.pending.pop(token,None)
        if not grant or grant[1]!=member(data): raise ValueError('授权失效或已使用')
        # Recheck source review state and data before returning the frozen preview.
        if visit_preview(root,{'member':grant[1],'ids':grant[2],'note':grant[3]['user_note']})!=grant[3]:
            raise ValueError('记录已变更，请重新授权')
        with cli.connect(root) as con: cli.audit(con,'visit_export')
        return grant[3]
    def revoke(self,root,data):
        token=field(data,'grant',128)
        grant=self.pending.get(token)
        if grant and grant[1]==member(data): self.pending.pop(token)
        with cli.connect(root) as con: cli.audit(con,'visit_revoke')
        return {'status':'revoked'}

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description='本地家庭健康管理；不会连接云端')
    p.add_argument('--vault',required=True)
    p.add_argument('--port',type=int,default=8765)
    p.add_argument('--vision-script')
    args=p.parse_args()
    root=cli.vault_path(args.vault)
    with cli.connect(root): pass
    from .health_web import serve
    script=Path(args.vision_script).resolve(strict=True) if args.vision_script else None
    serve(root,args.port,script)

if __name__=='__main__': main()
