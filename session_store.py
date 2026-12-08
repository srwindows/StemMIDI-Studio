"""Atomic local session journal. Never changes the project or imports MIDI."""
import os,pathlib,json,tempfile,fcntl,copy
class Session:
 def __init__(self,root):
  self.root=pathlib.Path(root);self.root.mkdir(parents=True,exist_ok=True)
  self.path=self.root/'session.json';self.lock=(self.root/'session.lock').open('a+')
  try:fcntl.flock(self.lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BaseException:self.lock.close();raise
  self.data={'schema':1,'draft':None,'pending':None,'last':None,'status':'new'}
  try:
   if self.path.exists():
    if self.path.is_symlink() or self.path.stat().st_size>1048576:raise ValueError('invalid session')
    d=json.loads(self.path.read_text())
    if not isinstance(d,dict) or d.get('schema')!=1 or not all(k in d for k in self.data):raise ValueError('invalid schema')
    draft=d['draft']
    if draft is not None and (not isinstance(draft,dict) or not isinstance(draft.get('prompt'),str) or len(draft['prompt'])>2000 or type(draft.get('seed'))!=int or not 0<=draft['seed']<=2147483647):raise ValueError('invalid draft')
    if d['last'] is not None and not isinstance(d['last'],dict):raise ValueError('invalid result')
    self.data=d
  except (OSError,ValueError,TypeError):
   self.data['status']='corrupt'
   # Keep broken evidence untouched until an intentional new write.
  if self.data['pending'] is not None:self.update(pending=None,status='interrupted')
 def update(self,**changes):
  if self.lock.closed:raise RuntimeError('session closed')
  d=dict(self.data,**changes)
  if d==self.data and self.path.is_file():return
  raw=json.dumps(d,ensure_ascii=False,allow_nan=False).encode()
  if len(raw)>1048576:raise ValueError('session too large')
  fd,tmp=tempfile.mkstemp(prefix='.session-',dir=self.root)
  try:
   with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
   os.replace(tmp,self.path)
   # macOS/filesystem may not support directory fsync. File data already synced.
   try:
    fd=os.open(self.root,os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)
   except OSError:pass
  finally:
   if os.path.exists(tmp):os.unlink(tmp)
  self.data=d
 def close(self):
  if not self.lock.closed:self.lock.close()
