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


def test_common_app_detection_uses_fixed_linux_catalogue(monkeypatch, tmp_path):
 monkeypatch.setattr(sys, 'platform', 'linux')
 chrome=tmp_path/'google-chrome'; chrome.write_text('#!/bin/sh'); chrome.chmod(0o755)
 monkeypatch.setattr('shutil.which', lambda name: str(chrome) if name == 'google-chrome' else None)
 detected=ApplicationLauncher().detect_common('Chrome')
 assert detected is not None and detected.name == 'Chrome'
 assert detected.executable == chrome.resolve()


def test_common_app_detection_rejects_model_paths(monkeypatch):
 monkeypatch.setattr(sys, 'platform', 'linux')
 assert ApplicationLauncher().detect_common('/usr/bin/google-chrome') is None


def test_non_windows_allowlisted_launch_still_uses_no_shell(monkeypatch, tmp_path):
 monkeypatch.setattr(sys, 'platform', 'linux')
 executable=tmp_path/'browser'; executable.write_text('fake'); executable.chmod(0o755)
 launcher=ApplicationLauncher(); launcher.allow('Chrome', executable)
 captured={}
 monkeypatch.setattr('subprocess.Popen', lambda args, **kwargs: captured.update(args=args, kwargs=kwargs) or 'process')
 assert launcher.launch('Chrome') == 'process'
 assert captured['args'] == [str(executable.resolve())]
 assert captured['kwargs']['shell'] is False and 'creationflags' not in captured['kwargs']
