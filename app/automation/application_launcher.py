"""Discover Windows Start Menu/Uninstall entries; launch only explicit executable allowlist items."""
from dataclasses import dataclass
from pathlib import Path
import os
import subprocess
import sys

@dataclass(frozen=True)
class InstalledApplication:
    name: str
    executable: Path

class ApplicationLauncher:
    REGISTRY_KEYS=(r"Software\Microsoft\Windows\CurrentVersion\Uninstall",r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")
    def __init__(self,allowed=None):self.allowed={str(k):Path(v).expanduser().resolve() for k,v in (allowed or {}).items()}
    @staticmethod
    def _require_windows():
        if sys.platform!="win32":raise RuntimeError("Application discovery/launch requires Windows")
    @staticmethod
    def _icon_executable(value):
        if not isinstance(value,str) or not value.strip():return None
        value=value.strip()
        if value.startswith('"'):
            end=value.find('"',1)
            value=value[1:end] if end>1 else value.strip('"')
        elif "," in value:value=value.rsplit(",",1)[0].strip()
        path=Path(os.path.expandvars(value))
        return path if path.suffix.casefold()==".exe" and path.is_file() else None
    def detect_installed(self):
        self._require_windows()
        found={}
        try:import winreg
        except ImportError:return []
        for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
            for base in self.REGISTRY_KEYS:
                try:
                    with winreg.OpenKey(hive,base) as root:
                        count=winreg.QueryInfoKey(root)[0]
                        for index in range(min(count,5000)):
                            try:
                                with winreg.OpenKey(root,winreg.EnumKey(root,index)) as entry:
                                    name=winreg.QueryValueEx(entry,"DisplayName")[0]
                                    icon=winreg.QueryValueEx(entry,"DisplayIcon")[0]
                                    executable=self._icon_executable(icon)
                                    if isinstance(name,str) and executable:found.setdefault((name.casefold(),str(executable).casefold()),InstalledApplication(name,executable.resolve()))
                            except (OSError,ValueError):continue
                except OSError:continue
        found.update({(a.name.casefold(),str(a.executable).casefold()):a for a in self._start_menu_apps()})
        return sorted(found.values(),key=lambda app:app.name.casefold())
    def _start_menu_apps(self):
        self._require_windows(); found=[]
        try:import win32com.client
        except ImportError:return found
        folders=[Path(os.environ.get("APPDATA",""))/"Microsoft/Windows/Start Menu/Programs",Path(os.environ.get("ProgramData",r"C:\ProgramData"))/"Microsoft/Windows/Start Menu/Programs"]
        shell=win32com.client.Dispatch("WScript.Shell"); scanned=0
        for folder in folders:
            if not folder.is_dir():continue
            for shortcut in folder.rglob("*.lnk"):
                scanned+=1
                if scanned>5000:return found
                try:
                    link=shell.CreateShortcut(str(shortcut)); path=Path(os.path.expandvars(link.TargetPath)).resolve()
                    if path.suffix.casefold()==".exe" and path.is_file():found.append(InstalledApplication(shortcut.stem,path))
                except Exception:continue
        return found
    def allow(self,name,executable):
        self._require_windows(); path=Path(executable).expanduser().resolve()
        if path.suffix.casefold()!=".exe" or not path.is_file():raise ValueError("Allowlist accepts only an existing executable file")
        if not name.strip() or len(name)>100 or any(ch in name for ch in "\\/:\n\r\t"):raise ValueError("Application alias is invalid")
        self.allowed[name]=path
    def remove(self,name):self.allowed.pop(name,None)
    def list_allowed(self):return dict(self.allowed)
    def launch(self,name):
        self._require_windows()
        if name not in self.allowed:raise PermissionError("Application is not in the user-approved launch allowlist")
        path=self.allowed[name]
        if not path.is_file():raise FileNotFoundError("Allowlisted application executable no longer exists")
        flags=getattr(subprocess,"DETACHED_PROCESS",0)|getattr(subprocess,"CREATE_NEW_PROCESS_GROUP",0)
        return subprocess.Popen([str(path)],shell=False,close_fds=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
