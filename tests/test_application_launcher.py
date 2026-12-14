import sys
import subprocess
import pytest
from app.automation.application_launcher import ApplicationLauncher

def test_allowlist_launch_uses_executable_only_no_shell(monkeypatch,tmp_path):
 monkeypatch.setattr(sys,'platform','win32')
 exe=tmp_path/'Editor.exe';exe.write_text('fake test executable')
 launcher=ApplicationLauncher();launcher.allow('Editor',exe)
 captured={}
 def fake_popen(args,**kwargs):captured.update(args=args,kwargs=kwargs);return 'process-handle'
 monkeypatch.setattr(subprocess,'Popen',fake_popen)
 assert launcher.launch('Editor')=='process-handle'
 assert captured['args']==[str(exe.resolve())] and captured['kwargs']['shell'] is False
 with pytest.raises(PermissionError):launcher.launch('Unknown')

def test_allowlist_rejects_non_exe_or_missing(monkeypatch,tmp_path):
 monkeypatch.setattr(sys,'platform','win32')
 launcher=ApplicationLauncher();txt=tmp_path/'program.txt';txt.write_text('x')
 with pytest.raises(ValueError):launcher.allow('Text',txt)
 with pytest.raises(ValueError):launcher.allow('Missing',tmp_path/'missing.exe')

def test_alias_rejects_path_like_names(monkeypatch,tmp_path):
 monkeypatch.setattr(sys,'platform','win32')
 launcher=ApplicationLauncher();exe=tmp_path/'app.exe';exe.write_text('x')
 for bad in ('../cmd','C:/x','a\\b','line\nbreak'):
  with pytest.raises(ValueError):launcher.allow(bad,exe)
 assert launcher.list_allowed()=={}

def test_registry_icon_parser_only_accepts_existing_executables(tmp_path):
 exe=tmp_path/'app.exe';exe.write_text('x')
 assert ApplicationLauncher._icon_executable(f'"{exe}",0')==exe
 assert ApplicationLauncher._icon_executable('powershell.exe -Command evil') is None
