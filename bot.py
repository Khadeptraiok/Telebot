import os, asyncio, re, uuid, zipfile, pathlib, shutil, shlex
import threading, logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters
ROOT=pathlib.Path(os.environ.get('RUNNER_DIR','./tools')).resolve(); ROOT.mkdir(parents=True,exist_ok=True)
ADMIN=int(os.environ['ADMIN_ID']); IMAGE='python:3.12-slim'; jobs={}
def allowed(u): return u.effective_user and u.effective_user.id==ADMIN and u.effective_chat.type=='private'
def tool(name):
 if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',name): raise ValueError('Tên không hợp lệ')
 p=ROOT/name
 if not p.is_dir(): raise ValueError('Không tìm thấy tool')
 return p
async def start(u,c):
 if allowed(u): await u.message.reply_text('PYTHON TOOL RUNNER\nGửi file .py hoặc .zip (main.py ở gốc).\n/list — danh sách\n/run ID [tham số]\n/stop ID — dừng\n/log ID — log\n/result ID — tải kết quả\n/delete ID — xóa')
async def upload(u,c):
 if not allowed(u): return
 d=u.message.document; suffix=pathlib.Path(d.file_name or '').suffix.lower()
 if suffix not in ('.py','.zip') or (d.file_size or 0)>20_000_000: return await u.message.reply_text('Chỉ nhận PY/ZIP tối đa 20 MB')
 name=uuid.uuid4().hex[:12]; p=ROOT/name; p.mkdir(); src=p/'src'; src.mkdir()
 try:
  f=await d.get_file(); temp=p/'upload'; await f.download_to_drive(temp)
  if suffix=='.py': shutil.move(temp,src/'main.py')
  else:
   with zipfile.ZipFile(temp) as z:
    infos=z.infolist()
    if len(infos)>500 or sum(i.file_size for i in infos)>50_000_000: raise ValueError('ZIP quá lớn')
    for i in infos:
     dest=(src/i.filename).resolve()
     if not dest.is_relative_to(src) or (i.external_attr>>16)&0o170000==0o120000: raise ValueError('ZIP không an toàn')
    z.extractall(src)
   temp.unlink()
  if not (src/'main.py').is_file(): raise ValueError('Thiếu main.py ở gốc ZIP')
  await u.message.reply_text(f'Đã lưu {name}. /run {name}')
 except Exception as e:
  shutil.rmtree(p,ignore_errors=True); await u.message.reply_text(str(e))
async def listing(u,c):
 if allowed(u): await u.message.reply_text('\n'.join(p.name for p in ROOT.iterdir() if p.is_dir()) or 'Kho trống')
async def docker(*args):
 p=await asyncio.create_subprocess_exec('docker',*args,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT); out,_=await p.communicate(); return p.returncode,out
async def execute(u,name,p,args):
 container='pyrunner-'+name; out=p/'output'; out.mkdir(exist_ok=True)
 cmd=['docker','run','--rm','--name',container,'--network','none','--memory','256m','--cpus','0.5','--pids-limit','64','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}','--tmpfs','/tmp:rw,size=32m','--mount',f'type=bind,src={p}/src,dst=/app,readonly','--mount',f'type=bind,src={out},dst=/output','-w','/output',IMAGE,'python','-u','/app/main.py',*args]
 try:
  proc=await asyncio.create_subprocess_exec(*cmd,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
  async def drain():
   with (p/'log.txt').open('wb') as f:
    total=0
    while chunk:=await proc.stdout.read(8192):
     if total<1000000: f.write(chunk[:1000000-total]); total+=len(chunk)
   return await proc.wait()
  try: code=await asyncio.wait_for(drain(),120); msg=f'Kết thúc: {code}'
  except asyncio.TimeoutError: msg='Hết 120 giây'
  finally: await docker('rm','-f',container)
  await u.message.reply_text(f'{name}: {msg}. /log {name} hoặc /result {name}')
 except Exception as e: await u.message.reply_text(f'Lỗi: {e}')
 finally: jobs.pop(name,None)
async def run(u,c):
 if not allowed(u): return
 try:
  code,_=await asyncio.wait_for(docker("info","--format","{{.ServerVersion}}"),10)
  if code: raise RuntimeError("Docker unavailable")
 except Exception:
  return await u.message.reply_text("Máy chủ chưa có Docker daemon. Không chạy tool trực tiếp để tránh lộ token. Cần VPS hoặc worker Docker riêng.")
 try:
  args=shlex.split(u.message.text.partition(' ')[2]); name=args.pop(0); p=tool(name)
  if name in jobs or len(jobs)>=2: raise ValueError('Đang chạy hoặc đủ 2 tác vụ')
  jobs[name]=asyncio.create_task(execute(u,name,p,args)); await u.message.reply_text('Đã đưa vào chạy')
 except Exception as e: await u.message.reply_text(str(e))
async def action(u,c):
 if not allowed(u): return
 try:
  name=c.args[0]; p=tool(name); cmd=u.message.text.split()[0].split('@')[0]
  if cmd=='/stop':
   if name not in jobs: raise ValueError('Không chạy')
   await docker('rm','-f','pyrunner-'+name); await u.message.reply_text('Đã yêu cầu dừng')
  elif cmd=='/delete':
   if name in jobs: raise ValueError('Dừng tool trước')
   shutil.rmtree(p); await u.message.reply_text('Đã xóa')
  elif cmd=='/log':
   with (p/'log.txt').open('rb') as f: await u.message.reply_document(f)
  else:
   if name in jobs: raise ValueError('Chờ tool kết thúc')
   files=[x for x in (p/'output').rglob('*') if x.is_file() and not x.is_symlink() and x.resolve().is_relative_to(p/'output')]
   if not files: raise ValueError('Không có kết quả')
   if sum(x.stat().st_size for x in files)>20_000_000: raise ValueError('Kết quả quá lớn')
   with zipfile.ZipFile(p/'result.zip','w',zipfile.ZIP_DEFLATED) as z:
    for x in files: z.write(x,x.relative_to(p/'output'))
   with (p/'result.zip').open('rb') as f: await u.message.reply_document(f)
 except Exception as e: await u.message.reply_text(str(e))
class Health(BaseHTTPRequestHandler):
 def do_GET(self):
  if self.path not in ('/', '/health'):
   self.send_error(404); return
  self.send_response(200); self.end_headers(); self.wfile.write(b'Process alive; Telegram connectivity not verified')
 def log_message(self,*args): pass

async def on_error(update, context):
 logging.warning('Telegram error: %s', type(context.error).__name__)

if __name__=='__main__':
 logging.basicConfig(level=logging.INFO)
 logging.getLogger('httpx').setLevel(logging.WARNING)
 server=ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','10000'))),Health)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 app=Application.builder().token(os.environ['BOT_TOKEN']).connect_timeout(30).read_timeout(45).write_timeout(45).get_updates_connect_timeout(30).get_updates_read_timeout(45).build()
 app.add_error_handler(on_error)
 for cmd,fn in [('start',start),('list',listing),('run',run),('stop',action),('delete',action),('log',action),('result',action)]: app.add_handler(CommandHandler(cmd,fn))
 app.add_handler(MessageHandler(filters.Document.ALL,upload)); app.run_polling(bootstrap_retries=-1, timeout=20)
