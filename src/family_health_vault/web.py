"""Single-user loopback UI. Session token is never placed in a URL or persisted."""
import hmac
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import tempfile
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import sqlite3
import subprocess
from . import cli, phase2

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Family Health Vault</title>
<link rel="stylesheet" href="/style">
<main><header><h1>家庭健康档案库</h1><p>本地运行 · 原件保留 · 人工审核</p></header>
<section><h2>解锁本次网页会话</h2><input id="token" type="password" placeholder="粘贴终端中的会话令牌" autocomplete="off"><button id="unlock">连接</button><button id="lock">锁定</button><p id="status" role="status"></p></section>
<div id="workspace" hidden>
<section><h2>批量归档</h2><label>成员代号 <input id="member" list="members" placeholder="P01"></label><datalist id="members"></datalist>
<label>报告日期 <input id="date" type="date"></label><label>类别 <select id="category"><option>体检</option><option>门诊</option><option>住院</option><option>影像</option><option>检验</option><option>处方</option><option>其他</option></select></label>
<label>医院 <input id="hospital"></label><label>选择多份同一成员、日期、类别的资料 <input id="files" type="file" multiple accept=".jpg,.jpeg,.png,.heic,.heif,.tif,.tiff,.webp,.pdf,.dcm"></label>
<button id="import">导入所选文件</button><pre id="queue"></pre></section>
<section><h2>查询与健康时间轴</h2><input id="query" placeholder="医院、类别、OCR 内容"><button id="search">查找当前成员</button><div id="results"></div></section>
<section id="detail" hidden><h2>原件与审核</h2><p id="record"></p><button id="preview">预览图片 / 下载其他原件</button><button id="ocr">本地 Vision OCR</button><img id="image" alt="原始报告预览" hidden>
<label>候选文字（核对原件后修改）<textarea id="text" rows="8"></textarea></label><button id="review">确认人工核对</button>
<div id="candidates"></div><h3>结构化指标（人工录入）</h3><div class="fields"><input id="item" placeholder="指标名称"><input id="value" placeholder="数值"><input id="unit" placeholder="原报告单位"><input id="range" placeholder="原报告参考范围"><input id="page" type="number" min="1" value="1" placeholder="页码"><input id="excerpt" placeholder="原报告文字"></div><label><input id="confirmed" type="checkbox">已核对数值、单位和来源</label><button id="metric">保存指标</button></section>
<section><h2>历年指标对比</h2><p>仅比较同名、同单位、已核对记录；不判断临床异常。</p><input id="trenditem" placeholder="指标名称"><input id="trendunit" placeholder="单位"><button id="trend">查询历史</button><div id="trends"></div></section>
</div></main><script src="/app"></script></html>"""
STYLE = """*{box-sizing:border-box}body{font:16px system-ui,sans-serif;background:#f3f5f7;color:#17252d;margin:0}main{max-width:980px;margin:auto;padding:20px}header{padding:10px 0}section{background:white;border:1px solid #dce4e8;border-radius:12px;padding:20px;margin:16px 0}h1,h2,h3{margin:0 0 14px}label{display:block;margin:10px 0}input,select,textarea,button{font:inherit;padding:9px;border:1px solid #9aabb3;border-radius:6px;max-width:100%;margin:4px}button{background:#185b61;color:white;cursor:pointer}textarea{width:100%}img{max-width:100%;height:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}.fields{display:flex;flex-wrap:wrap}.entry{display:flex;gap:8px;align-items:center;justify-content:space-between;border-top:1px solid #ddd;padding:8px;flex-wrap:wrap}p{overflow-wrap:anywhere}[hidden]{display:none!important}"""
APP = r"""'use strict';
const $=id=>document.getElementById(id);let token='', selected=null, blob=null, busy=false;
const status=t=>{$('status').textContent=t};
async function api(path, body=null, binary=false){
 const headers={'X-FHV-Token':token};let method='GET';
 if(body!==null){method='POST';if(!binary){headers['Content-Type']='application/json';body=JSON.stringify(body)}else{headers['Content-Type']='application/octet-stream'}}
 const res=await fetch(path,{method,headers,body,cache:'no-store',credentials:'omit'});
 if(!res.ok){let msg='请求失败 '+res.status;try{msg=(await res.json()).error||msg}catch{}throw Error(msg)}
 return res;
}
const call=async(p,b=null)=>await (await api(p,b)).json();
function params(obj){return '?'+new URLSearchParams(obj)}
async function perform(fn){
 if(busy)return;
 busy=true;$('workspace').inert=true;$('unlock').disabled=true;
 try{await fn()}catch(e){status(e.message)}finally{busy=false;$('workspace').inert=false;$('unlock').disabled=false}
}
function act(id,fn){$(id).onclick=()=>perform(fn)}
function suggestions(rows){
 $('candidates').replaceChildren();
 for(const r of rows)add($('candidates'),'第 '+r.page+' 页 · '+r.source_excerpt,'填入候选',()=>{
  for(const k of ['item','value','unit','page'])$(k).value=r[k];
  $('range').value=r.reference_range;$('excerpt').value=r.source_excerpt;$('confirmed').checked=false;
 });
}
$('text').oninput=()=>{suggestions([]);$('confirmed').checked=false};
document.querySelector('.fields').oninput=()=>{$('confirmed').checked=false};

function clearPreview(){if(blob)URL.revokeObjectURL(blob);blob=null;$('image').removeAttribute('src');$('image').hidden=true}
function clearDetail(){suggestions([]);$('page').value='1';selected=null;clearPreview();$('detail').hidden=true;$('text').value='';$('record').textContent='';for(const k of ['item','value','unit','range','excerpt'])$(k).value='';$('confirmed').checked=false}
function add(parent,text,label,fn){const div=document.createElement('div');div.className='entry';const span=document.createElement('span');span.textContent=text;div.append(span);if(fn){const b=document.createElement('button');b.textContent=label;b.onclick=()=>perform(fn);div.append(b)}parent.append(div)}
async function loadMembers(){const list=await call('/api/members');$('members').replaceChildren();for(const member of list){const opt=document.createElement('option');opt.value=member;$('members').append(opt)}}
act('unlock',async()=>{if(token)return;token=$('token').value;$('token').value='';try{await loadMembers();$('workspace').hidden=false;status('已连接，仅本机访问')}catch(e){token='';throw e}});
$('lock').onclick=()=>{token='';document.body.replaceChildren();location.replace('/')};
$('member').oninput=()=>{clearDetail();for(const id of ['results','trends','queue'])$(id).replaceChildren();$('files').value=''};
act('import',async()=>{const member=$('member').value.trim(),date=$('date').value,category=$('category').value,hospital=$('hospital').value,files=Array.from($('files').files);if(!member||!date||!files.length)throw Error('请选择文件、成员及真实报告日期');if(files.length>100)throw Error('单次最多100份');$('queue').textContent='';$('import').disabled=true;try{for(const file of files){try{const q=params({member,date,category,hospital,name:file.name});const r=await(await api('/api/import'+q,file,true)).json();$('queue').textContent+=file.name+'：'+(r.status==='duplicate'?'重复，保留原记录':'已归档，待审核')+'\\n'}catch(e){$('queue').textContent+=file.name+'：失败 '+e.message+'\\n'}}await loadMembers()}finally{$('import').disabled=false;$('files').value=''}});
act('search',async()=>{clearDetail();const rows=await call('/api/records'+params({member:$('member').value.trim(),query:$('query').value}));$('results').replaceChildren();for(const row of rows)add($('results'),row.event_date+' | '+row.category+' | '+row.hospital+' | '+row.original_name+' | '+row.review_status,'查看',async()=>{clearDetail();selected=row;const r=await call('/api/record'+params({member:row.member,id:row.id}));$('record').textContent=r.event_date+' / '+r.original_name;$('text').value=r.ocr_text;suggestions(r.candidates);$('detail').hidden=false})});
function selectedParams(){if(!selected)throw Error('请先选择报告');return {member:selected.member,id:selected.id}}
act('preview',async()=>{clearPreview();const res=await api('/api/original'+params(selectedParams()));const data=await res.blob();blob=URL.createObjectURL(data);if(data.type.startsWith('image/')){$('image').src=blob;$('image').hidden=false}else{const a=document.createElement('a');a.href=blob;a.download='medical-original'+(selected.original_name.match(/\\.[a-z0-9]+$/i)||[''])[0];a.click()}});
act('ocr',async()=>{const r=await call('/api/ocr',selectedParams());$('text').value=r.text;suggestions(r.candidates);status('OCR 候选文字，待人工审核')});
act('review',async()=>{await call('/api/review',{...selectedParams(),text:$('text').value});status('已保存人工核对状态')});
act('metric',async()=>{await call('/api/measurement',{...selectedParams(),item:$('item').value,value:$('value').value,unit:$('unit').value,reference_range:$('range').value,page:$('page').value,source_excerpt:$('excerpt').value,confirmed:$('confirmed').checked});$('confirmed').checked=false;status('指标已保存')});
act('trend',async()=>{const member=$('member').value.trim();const rows=await call('/api/trend'+params({member,item:$('trenditem').value,unit:$('trendunit').value}));$('trends').replaceChildren();for(const r of rows)add($('trends'),r.event_date+' | '+r.value+' '+r.unit+' | 参考 '+r.reference_range+' | 原件 '+r.record_id+' 第 '+r.page+' 页','撤回',async()=>{if(confirm('撤回此指标？原件不会删除。')){await call('/api/withdraw',{member,id:r.id});setTimeout(()=>$('trend').click(),0)}})});
"""
class Handler(BaseHTTPRequestHandler):
    def send_error(self, code, message=None, explain=None):
        self.close_connection = True
        self.json({'error':'请求无效'},code)

    def log_message(self,*args):
        pass
    def setup(self):
        super().setup()
        self.connection.settimeout(15)
    def reply(self,code,body,ctype='application/json',download=False):
        if not isinstance(body,bytes): body=body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type',ctype)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; img-src blob:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.send_header('X-Frame-Options','DENY')
        if download: self.send_header('Content-Disposition','attachment')
        self.end_headers()
        self.wfile.write(body)
    def json(self,data,code=200):
        self.reply(code,json.dumps(data,ensure_ascii=False),'application/json; charset=utf-8')
    def deny(self):
        self.json({'error':'请求未授权'},403)
    def host_ok(self):
        return self.headers.get_all('Host')==[self.server.host]
    def authorized(self):
        token=self.headers.get('X-FHV-Token','')
        return len(self.headers.get_all('X-FHV-Token',[]))==1 and token.isascii() and hmac.compare_digest(token,self.server.token)
    def read_body(self,limit):
        if 'Transfer-Encoding' in self.headers or len(self.headers.get_all('Content-Length',[]))!=1:
            raise ValueError('无效请求长度')
        n=int(self.headers['Content-Length'])
        if n<0 or n>limit: raise ValueError('文件或请求超过限制')
        body=self.rfile.read(n)
        if len(body)!=n: raise ValueError('请求不完整')
        return body
    def args(self):
        return {k:v[0] for k,v in parse_qs(urlsplit(self.path).query,keep_blank_values=True,max_num_fields=12).items()}
    def handle_action(self,post):
        if not self.host_ok() or not self.path.startswith('/'):
            return self.deny()
        path=urlsplit(self.path).path
        if not post and path in ('/','/style','/app'):
            body,ctype={'/':(PAGE,'text/html'),'/style':(STYLE,'text/css'),'/app':(APP,'application/javascript')}[path]
            return self.reply(200,body,ctype+'; charset=utf-8')
        if not self.authorized() or ((post or 'Origin' in self.headers) and self.headers.get_all('Origin')!=['http://'+self.server.host]):
            return self.deny()
        root=self.server.root
        try:
            q=self.args()
            if not post:
                if path=='/api/members': result=phase2.members(root)
                elif path=='/api/records': result=phase2.records(root,q['member'],q.get('query',''))
                elif path=='/api/record':
                    result=cli.show(root,SimpleNamespace(member=q['member'],id=q['id']))
                    result['candidates']=phase2.candidates(result['ocr_text'])
                elif path=='/api/trend': result=phase2.trend(root,q['member'],q['item'],q['unit'])
                elif path=='/api/original':
                    p=phase2.original(root,q['member'],q['id'])
                    if p.stat().st_size>phase2.MAX_FILE: raise ValueError('原件超过网页预览限制；请本地查看')
                    with cli.input_file(p) as f: content=f.read(phase2.MAX_FILE+1)
                    if len(content)>phase2.MAX_FILE: raise ValueError('文件超过限制')
                    mime={'.jpg':'image/jpeg','.jpeg':'image/jpeg','.png':'image/png','.webp':'image/webp'}.get(p.suffix,'application/octet-stream')
                    return self.reply(200,content,mime,not mime.startswith('image/'))
                else: return self.json({'error':'未找到'},404)
            elif path=='/api/import':
                if self.headers.get_all('Content-Type')!=['application/octet-stream']:
                    raise ValueError('无效文件请求')
                name=q['name']
                if len(q.get('hospital',''))>200: raise ValueError('医院名称过长')
                if name in ('.','..') or Path(name).name!=name or '\\' in name or len(name)>240 or any(ord(c)<32 for c in name):
                    raise ValueError('非法文件名')
                if Path(name).suffix.lower() not in cli.EXTENSIONS or q['category'] not in cli.CATEGORIES:
                    raise ValueError('无效文件类型或类别')
                data=self.read_body(phase2.MAX_FILE)
                if not data: raise ValueError('空文件')
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    p=Path(tmp)/name
                    with p.open('xb') as f: f.write(data)
                    result=cli.ingest(root,SimpleNamespace(file=str(p),member=q['member'],date=q['date'],category=q['category'],hospital=q.get('hospital',''),ocr_text=None))
            else:
                if self.headers.get_all('Content-Type')!=['application/json']: raise ValueError('无效请求类型')
                q=json.loads(self.read_body(2_100_000))
                if not isinstance(q,dict) or not all(isinstance(q.get(k),str) for k in ('member','id')): raise ValueError('无效请求')
                if path=='/api/review': result=phase2.save_review(root,q['member'],q['id'],q['text'])
                elif path=='/api/ocr': result=phase2.run_ocr(root,q['member'],q['id'],self.server.script)
                elif path=='/api/measurement': result=phase2.measurement(root,q['member'],q['id'],q)
                elif path=='/api/withdraw': result=phase2.withdraw(root,q['member'],q['id'])
                else: return self.json({'error':'未找到'},404)
            return self.json(result)
        except (RecursionError,ValueError,KeyError,TypeError,AttributeError,OverflowError,UnicodeError):
            return self.json({'error':'输入无效、记录不存在或操作未满足前置条件；请核对资料'},400)
        except (OSError,sqlite3.Error,subprocess.SubprocessError):
            return self.json({'error':'本地操作失败；请检查权限、磁盘及 OCR 配置'},500)
    def do_GET(self):
        with self.server.guard:
            self.handle_action(False)

    def do_POST(self):
        with self.server.guard:
            self.handle_action(True)

def make_server(root,port=8765,script=None):
    phase2.migrate(root)
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.guard=threading.Lock()
    server.root=root
    server.host='127.0.0.1:'+str(server.server_port)
    server.token=secrets.token_urlsafe(32)
    server.script=script
    return server

def serve(root,port,script):
    with make_server(root,port,script) as server:
        print('浏览器打开 http://'+server.host,flush=True)
        print('本次会话令牌（仅粘贴至该网页，不分享）：'+server.token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
