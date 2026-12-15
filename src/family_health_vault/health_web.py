"""Phase 3 UI: same loopback session, no external scripts, push or model calls."""
import datetime as dt
from http.server import HTTPServer
import json
import secrets
import sqlite3
from urllib.parse import urlsplit
from . import web, phase3, phase2

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>家庭健康管理</title><link rel="stylesheet" href="/style"><main><header><h1>家庭健康管理</h1><p>家庭药箱 · 人工提醒 · 就诊资料</p><a href="/">返回档案管理</a></header>
<section><input id="token" type="password" placeholder="终端会话令牌" autocomplete="off"><button id="unlock">连接</button><button id="lock">锁定</button><p id="status" role="status"></p></section>
<div id="workspace" hidden><section><label>当前成员代号<input id="member" placeholder="P01"></label><label>查看日期（本机日期）<input id="day" type="date"></label><button id="refresh">刷新当前成员</button></section>
<section><h2>家庭药箱</h2><p>仅管理库存与有效期，不推断剂量、疗程或是否适合服用。</p><input id="name" placeholder="药盒名称"><input id="qty" type="number" min="0" placeholder="库存数量"><input id="unit" placeholder="库存单位，如盒"><label>有效期（未知留空）<input id="expiry" type="date"></label><textarea id="mednote" rows="2" placeholder="人工备注"></textarea><button id="medsave">保存药品</button><button id="medclear">新建</button><div id="meds"></div></section>
<section><h2>用药 / 复查 / 就诊提醒</h2><p>提醒只来自人工录入；仅打开网页后显示，不后台推送。已确认不代表实际服药。</p><select id="kind"><option value="medication">用药</option><option value="followup">复查</option><option value="appointment">就诊</option></select><input id="title" placeholder="提醒标题"><textarea id="instruction" rows="2" placeholder="医生或本人确认的原文，不自动生成"></textarea><label>起始日期<input id="start" type="date"></label><label>时间<input id="at" type="time"></label><select id="rec"><option value="once">一次</option><option value="daily">每日</option></select><label>每日计划截止日期<input id="end" type="date"></label><input id="source" placeholder="关联档案ID（可选）"><label><input id="confirmed" type="checkbox">我已核对提醒计划</label><button id="remadd">添加</button><h3>当日提醒</h3><div id="due"></div><h3>全部有效计划</h3><div id="plans"></div></section>
<section><h2>就诊前资料 / AI 授权副本</h2><p>仅选择已审核记录。默认只导出日期、类别、匿名来源编号和你手写的备注。不会发送给任何模型。</p><button id="load">加载已审核记录</button><div id="records"></div><textarea id="note" rows="4" placeholder="手工整理症状、问题及必要的脱敏摘要"></textarea><button id="preview">预览</button><pre id="previewtext"></pre><label><input id="consent" type="checkbox">已检查预览内容，授权一次性导出</label><button id="grant">生成120秒授权</button><button id="download" disabled>下载授权副本</button><button id="revoke" disabled>撤销授权</button><p>下载位置由浏览器决定，请保存在加密卷；关闭服务使所有授权失效。</p></section>
</div></main><script src="/health-app"></script></html>"""
APP = """'use strict';
const $=id=>document.getElementById(id);let token='',medid='',grant='',grantMember='',previewData=null,epoch=0;
const status=t=>{$('status').textContent=t};
const member=()=>{const m=$('member').value.trim();if(!m)throw Error('请输入成员代号');return m};
const qs=o=>'?'+new URLSearchParams(o);
function localDay(){const d=new Date();return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')}
async function api(path,body=null){const e=epoch;const headers={'X-FHV-Token':token};let method='GET';if(body!==null){method='POST';headers['Content-Type']='application/json';body=JSON.stringify(body)}const res=await fetch('/health-api/'+path,{method,headers,body,credentials:'omit',cache:'no-store'});const x=await res.json();if(e!==epoch)throw Error('会话已切换');if(!res.ok)throw Error(x.error||'请求失败');return x}
function act(id,fn){$(id).onclick=async()=>{try{await fn()}catch(e){if(token)status(e.message)}}}
function entry(parent,text,buttons=[]){const row=document.createElement('div');row.className='entry';const span=document.createElement('span');span.textContent=text;row.append(span);for(const [label,fn] of buttons){const b=document.createElement('button');b.textContent=label;b.onclick=async()=>{try{await fn()}catch(e){status(e.message)}};row.append(b)}parent.append(row)}
function resetMed(){medid='';for(const id of ['name','qty','unit','expiry','mednote'])$(id).value=''}
function clearGrant(){grant='';grantMember='';$('download').disabled=true;$('revoke').disabled=true}
async function revoke(){const g=grant,m=grantMember;clearGrant();if(g)await api('revoke',{member:m,grant:g})}
function clearVisit(){$('records').replaceChildren();$('previewtext').textContent='';$('note').value='';$('consent').checked=false;previewData=null;clearGrant()}
async function refresh(){const m=member(),day=$('day').value;const [meds,due,plans]=await Promise.all([api('medicines'+qs({member:m,day})),api('due'+qs({member:m,day})),api('plans'+qs({member:m}))]);if(m!==member())return;for(const id of ['meds','due','plans'])$(id).replaceChildren();
for(const r of meds){const exp=r.expiry_status==='unknown'?'有效期未知':r.expiry_status==='past'?'已过有效期':r.expiry_status==='within_30_days'?'有效期临近':r.expiry;entry($('meds'),r.name+' | '+r.quantity+' '+r.unit+' | '+exp,[['编辑',()=>{medid=r.id;$('name').value=r.name;$('qty').value=r.quantity;$('unit').value=r.unit;$('expiry').value=r.expiry;$('mednote').value=r.note}],['归档',async()=>{if(confirm('归档药品？保留历史。')){await api('medarchive',{member:m,id:r.id});await refresh()}}]])}
for(const r of due)entry($('due'),r.at_time+' | '+r.title+' | '+r.instruction+' | '+({pending:'待确认',acknowledged:'已确认提醒',skipped:'已跳过'}[r.state]),[['确认提醒',async()=>{await api('action',{member:m,id:r.id,day,state:'acknowledged'});await refresh()}],['跳过',async()=>{await api('action',{member:m,id:r.id,day,state:'skipped'});await refresh()}],['重置',async()=>{await api('action',{member:m,id:r.id,day,state:'pending'});await refresh()}]]);
for(const r of plans)entry($('plans'),r.start_date+' 至 '+r.end_date+' '+r.at_time+' | '+r.title,[['停止计划',async()=>{if(confirm('停止提醒？不会删除历史。')){await api('remarchive',{member:m,id:r.id});await refresh()}}]])}
$('day').value=localDay();$('start').value=localDay();
act('unlock',async()=>{token=$('token').value;$('token').value='';try{await api('ping');$('workspace').hidden=false;status('已连接，仅本机访问')}catch(e){token='';status(e.message)}});
act('lock',async()=>{try{await revoke()}catch{}epoch++;token='';$('workspace').hidden=true;resetMed();clearVisit();for(const id of ['member','title','instruction','source','at','end'])$(id).value='';$('confirmed').checked=false;for(const id of ['meds','due','plans'])$(id).replaceChildren();status('已锁定网页会话；关闭服务可使所有授权失效')});
$('member').onchange=async()=>{try{await revoke()}catch{}epoch++;resetMed();clearVisit();for(const id of ['meds','due','plans'])$(id).replaceChildren()};
act('refresh',refresh);act('medclear',resetMed);
act('medsave',async()=>{await api('medsave',{member:member(),id:medid,name:$('name').value,quantity:$('qty').value,unit:$('unit').value,expiry:$('expiry').value,note:$('mednote').value});resetMed();await refresh()});
act('remadd',async()=>{await api('remadd',{member:member(),kind:$('kind').value,title:$('title').value,instruction:$('instruction').value,start_date:$('start').value,at_time:$('at').value,recurrence:$('rec').value,end_date:$('end').value,source_id:$('source').value,confirmed:$('confirmed').checked});$('confirmed').checked=false;await refresh()});
act('load',async()=>{await revoke();clearVisit();const rows=await api('records'+qs({member:member()}));for(const row of rows){const l=document.createElement('label'),c=document.createElement('input');c.type='checkbox';c.value=row.id;c.onchange=invalidate;l.append(c,document.createTextNode(row.event_date+' | '+row.category+' | '+row.original_name));$('records').append(l)}});
function data(){return {member:member(),ids:Array.from($('records').querySelectorAll('input:checked')).map(x=>x.value),note:$('note').value}}
async function invalidate(){previewData=null;$('previewtext').textContent='';$('consent').checked=false;try{await revoke()}catch{}}
$('note').oninput=invalidate;
act('preview',async()=>{await revoke();$('consent').checked=false;const d=data(),result=await api('preview',d);if(JSON.stringify(data())!==JSON.stringify(d))return;previewData=JSON.stringify(d);$('previewtext').textContent=JSON.stringify(result,null,2)});
act('grant',async()=>{await revoke();const d=data();if(previewData!==JSON.stringify(d)||!$('consent').checked)throw Error('请先预览并确认');const r=await api('grant',{...d,confirmed:true});if(previewData!==JSON.stringify(d)||!$('consent').checked){await api('revoke',{member:d.member,grant:r.grant});return}grant=r.grant;grantMember=d.member;$('download').disabled=false;$('revoke').disabled=false;$('previewtext').textContent=JSON.stringify(r.preview,null,2);status('一次性授权已生成，120秒后失效')});
act('download',async()=>{const g=grant,m=grantMember;clearGrant();const out=await api('redeem',{member:m,grant:g});const url=URL.createObjectURL(new Blob([JSON.stringify(out,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='fhv-visit.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);$('consent').checked=false;status('授权已使用；文件仍需人工保管')});
act('revoke',async()=>{await revoke();$('consent').checked=false;status('已撤销')});
"""
class Handler(web.Handler):
    def handle_action(self,post):
        path=urlsplit(self.path).path
        if not self.host_ok(): return self.deny()
        if not post and path=='/':
            page=web.PAGE.replace('</header>','<p><a href="/health">进入家庭健康管理</a></p></header>',1)
            return self.reply(200,page,'text/html; charset=utf-8')
        if not post and path in ('/health','/health-app'):
            return self.reply(200,PAGE if path=='/health' else APP,'text/html; charset=utf-8' if path=='/health' else 'application/javascript; charset=utf-8')
        if not path.startswith('/health-api/'): return super().handle_action(post)
        if not self.authorized() or (post and self.headers.get('Origin')!='http://'+self.server.host): return self.deny()
        root=self.server.root
        try:
            op=path.removeprefix('/health-api/')
            if not post:
                q=self.args()
                if op=='ping': result={'status':'local'}
                elif op=='medicines': result=phase3.medicine_list(root,q['member'],dt.date.today().isoformat())
                elif op=='due': result=phase3.reminder_list(root,q['member'],q['day'])
                elif op=='plans': result=phase3.plans(root,q['member'])
                elif op=='records': result=[r for r in phase2.records(root,q['member']) if r['review_status']=='reviewed']
                else: return self.json({'error':'未找到'},404)
            else:
                if self.headers.get('Content-Type')!='application/json': raise ValueError('请求类型无效')
                q=json.loads(self.read_body(65536))
                if not isinstance(q,dict): raise ValueError('请求无效')
                methods={'medsave':phase3.medicine_save,'remadd':phase3.reminder_add,'action':phase3.reminder_action,'preview':phase3.visit_preview,'grant':self.server.grants.issue,'redeem':self.server.grants.redeem,'revoke':self.server.grants.revoke}
                if op=='medarchive': result=phase3.archive(root,'medicines',q)
                elif op=='remarchive': result=phase3.archive(root,'reminders',q)
                elif op in methods: result=methods[op](root,q)
                else: return self.json({'error':'未找到'},404)
            return self.json(result)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError,UnicodeError):
            return self.json({'error':'输入无效、记录不存在或授权已失效'},400)
        except (OSError,sqlite3.Error):
            return self.json({'error':'本地操作失败'},500)

def make_server(root,port=8765,script=None):
    phase3.migrate(root)
    s=HTTPServer(('127.0.0.1',port),Handler)
    s.root=root;s.host='127.0.0.1:'+str(s.server_port);s.token=secrets.token_urlsafe(32);s.script=script;s.grants=phase3.Grants()
    return s

def serve(root,port,script):
    with make_server(root,port,script) as s:
        print('浏览器打开 http://'+s.host+'/health',flush=True)
        print('本次会话令牌（仅粘贴至该网页，不分享）：'+s.token,flush=True)
        try:s.serve_forever()
        except KeyboardInterrupt:pass
