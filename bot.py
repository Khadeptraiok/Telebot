import os, asyncio, re, uuid, zipfile, pathlib, shutil, shlex
import threading, logging, sys, signal, resource, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters
ROOT=pathlib.Path(os.environ.get('RUNNER_DIR','./tools')).resolve(); ROOT.mkdir(parents=True,exist_ok=True)
ADMIN=int(os.environ['ADMIN_ID']); jobs={}
def allowed(u): return u.effective_user and u.effective_user.id==ADMIN and u.effective_chat.type=='private'
def tool(name):
 if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',name): raise ValueError('Tên không hợp lệ')
 p=ROOT/name
 if not p.is_dir(): raise ValueError('Không tìm thấy tool')
 return p
async def start(u,c):
 if allowed(u): await u.message.reply_text('ROSE V2 — chỉ chạy tool tin cậy\nGửi file .py hoặc .zip (main.py ở gốc).\n/list — danh sách\n/run ID [tham số]\n/stop ID — dừng\n/log ID — log\n/result ID — tải kết quả\n/delete ID — xóa')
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
processes={}
def limits():
 resource.setrlimit(resource.RLIMIT_CPU,(90,90))
 resource.setrlimit(resource.RLIMIT_AS,(384*1024**2,384*1024**2))
 resource.setrlimit(resource.RLIMIT_FSIZE,(20*1024**2,20*1024**2))
 resource.setrlimit(resource.RLIMIT_NOFILE,(128,128))
def kill(proc):
 try: os.killpg(proc.pid,signal.SIGKILL)
 except ProcessLookupError: pass
async def execute(u,name,p,args):
 out=p/'output'; out.mkdir(exist_ok=True)
 proc=None
 try:
  env={'PATH':os.defpath,'HOME':str(out),'TMPDIR':str(out),'LANG':'C.UTF-8','PYTHONUNBUFFERED':'1','OUTPUT_DIR':str(out)}
  proc=await asyncio.create_subprocess_exec(sys.executable,'-u',str(p/'src'/'main.py'),*args,cwd=out,env=env,stdin=asyncio.subprocess.DEVNULL,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT,start_new_session=True,preexec_fn=limits)
  processes[name]=proc
  async def drain():
   with (p/'log.txt').open('wb') as f:
    total=0
    while chunk:=await proc.stdout.read(8192):
     if total<1000000: f.write(chunk[:1000000-total]); total+=len(chunk)
   return await proc.wait()
  try: code=await asyncio.wait_for(drain(),120); msg=f'Kết thúc: {code}'
  except asyncio.TimeoutError: msg='Hết 120 giây'
  finally: kill(proc); await proc.wait()
  await u.message.reply_text(f'{name}: {msg}. /log {name} hoặc /result {name}')
 except Exception as e: await u.message.reply_text(f'Lỗi: {e}')
 finally:
  if proc: kill(proc)
  processes.pop(name,None); jobs.pop(name,None)
async def run(u,c):
 if not allowed(u): return
 try:
  args=shlex.split(u.message.text.partition(' ')[2]);
  if not args: raise ValueError('Cú pháp: /run ID [tham số]. Xem /list')
  name=args.pop(0); p=tool(name)
  if jobs: raise ValueError('Chỉ chạy một tool mỗi lần')
  if os.environ.get('ALLOW_TRUSTED_TOOLS')!='1': raise ValueError('Admin cần bật ALLOW_TRUSTED_TOOLS=1 trên Render sau khi đọc cảnh báo bảo mật.')
  jobs[name]=asyncio.create_task(execute(u,name,p,args)); await u.message.reply_text('Đã đưa vào chạy')
 except Exception as e: await u.message.reply_text(str(e))
async def action(u,c):
 if not allowed(u): return
 try:
  if not c.args: raise ValueError("Thiếu ID. Xem /list")
  name=c.args[0]; p=tool(name); cmd=u.message.text.split()[0].split('@')[0]
  if cmd=='/stop':
   if name not in jobs: raise ValueError('Không chạy')
   if name not in processes: raise ValueError('Đang khởi động, thử lại')
   kill(processes[name]); await u.message.reply_text('Đã yêu cầu dừng')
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
