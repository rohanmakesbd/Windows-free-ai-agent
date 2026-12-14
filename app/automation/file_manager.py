"""User-scoped file operations. No delete or overwrite primitives are exposed."""
from pathlib import Path
import hashlib
import os
import shutil

class SafeFileManager:
    def __init__(self, allowed_directories): self.allowed = [Path(p).expanduser().resolve() for p in allowed_directories]
    def validate(self, raw_path):
        path=Path(raw_path).expanduser().resolve()
        if not any(path==root or root in path.parents for root in self.allowed):raise PermissionError("Path is outside configured allowed directories")
        return path
    @staticmethod
    def _simple_name(name):
        if not isinstance(name,str) or not name or name!=name.strip() or name in (".","..") or name.endswith(".") or any(ord(c)<32 or c in '<>:"/\\\\|?*' for c in name):raise ValueError("Name must be a valid simple Windows path component")
        stem=name.split(".",1)[0].upper()
        reserved={"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}
        if stem in reserved:raise ValueError("Windows device names cannot be used as file/folder names")
        return name
    def info(self,raw_path):
        p=self.validate(raw_path); stat=p.stat()
        return {"name":p.name,"is_file":p.is_file(),"is_dir":p.is_dir(),"size":stat.st_size if p.is_file() else None,"modified":stat.st_mtime}
    def search(self,root,query,kind="all",max_results=100,max_entries=10000,task=None):
        base=self.validate(root)
        if kind not in ("all","file","folder"):raise ValueError("kind must be all, file, or folder")
        if not isinstance(query,str):raise ValueError("Search query must be text")
        max_results=max(1,min(int(max_results),100)); max_entries=max(1,min(int(max_entries),10000))
        if not base.is_dir():raise NotADirectoryError("Search root must be a directory")
        needle=query.casefold().strip()
        if not needle:raise ValueError("Search query cannot be empty")
        found=[]; stack=[base]; visited=0
        while stack and len(found)<max_results and visited<max_entries:
            if task:task.checkpoint()
            directory=stack.pop()
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        visited+=1
                        if visited>max_entries:break
                        try:
                            if entry.is_symlink():continue
                            is_dir=entry.is_dir(follow_symlinks=False); is_file=entry.is_file(follow_symlinks=False)
                            if needle in entry.name.casefold() and ((kind=="all") or (kind=="folder" and is_dir) or (kind=="file" and is_file)):
                                found.append(str(Path(entry.path)))
                            if is_dir:stack.append(Path(entry.path))
                        except OSError:continue
                        if len(found)>=max_results:break
            except OSError:continue
        return {"matches":found,"visited_entries":visited,"truncated":bool(stack) or visited>=max_entries}
    def create_folder(self,raw_path):
        p=self.validate(raw_path); self._simple_name(p.name); p.mkdir(parents=True,exist_ok=False); return p
    @staticmethod
    def _identity(stat):return (stat.st_dev,stat.st_ino)
    @classmethod
    def _remove_created(cls,path,identity):
        try:
            if identity is not None and cls._identity(path.stat())==identity:path.unlink()
        except OSError:pass
    def create_file(self,raw_path,content="",task=None):
        p=self.validate(raw_path); self._simple_name(p.name)
        p.parent.mkdir(parents=True,exist_ok=True); identity=None
        try:
            with p.open("x",encoding="utf-8") as f:
                identity=self._identity(os.fstat(f.fileno()))
                if task:task.checkpoint()
                f.write(content)
        except Exception:
            self._remove_created(p,identity)
            raise
        return p
    def _source_file(self,raw_path):
        p=self.validate(raw_path)
        if not p.is_file():raise FileNotFoundError("Selected source file does not exist")
        return p
    def copy_file(self,source,destination,task=None):
        src=self._source_file(source); dst=self.validate(destination)
        if src==dst:raise ValueError("Source and destination must differ")
        dst.parent.mkdir(parents=True,exist_ok=True); identity=None
        try:
            with src.open("rb") as inp, dst.open("xb") as out:
                identity=self._identity(os.fstat(out.fileno()))
                while True:
                    if task:task.checkpoint()
                    block=inp.read(1024*1024)
                    if not block:break
                    out.write(block)
            shutil.copystat(src,dst,follow_symlinks=False)
        except Exception:
            self._remove_created(dst,identity)
            raise
        return dst
    @staticmethod
    def _digest(path,task=None):
        digest=hashlib.sha256()
        with path.open("rb") as file:
            for block in iter(lambda:file.read(1024*1024),b""):
                if task:task.checkpoint()
                digest.update(block)
        return digest.digest()
    def move_file(self,source,destination,task=None):
        src=self._source_file(source); dst=self.validate(destination)
        if src==dst:raise ValueError("Source and destination must differ")
        source_identity=self._identity(src.stat()); self.copy_file(src,dst,task); destination_identity=self._identity(dst.stat())
        try:
            if self._digest(src,task)!=self._digest(dst,task):raise OSError("Destination verification failed; original retained")
            if self._identity(src.stat())!=source_identity:raise OSError("Source changed during move; original retained")
            if task:task.checkpoint()
            src.unlink()
        except Exception:
            self._remove_created(dst,destination_identity)
            raise
        return dst
    def rename_file(self,source,new_name,task=None):
        src=self._source_file(source); name=self._simple_name(new_name); dst=self.validate(src.with_name(name))
        if src==dst:raise ValueError("New name must differ from current name")
        return self.move_file(src,dst,task)
