import pytest
from app.automation.file_manager import SafeFileManager
from app.security.permissions import PermissionEngine,Risk

def test_path_scope_and_no_overwrite(tmp_path):
 allowed=tmp_path/"allowed"; allowed.mkdir(); fm=SafeFileManager([allowed]); fm.create_file(allowed/"hello.txt","hi")
 with pytest.raises(FileExistsError): fm.create_file(allowed/"hello.txt","replace")
 with pytest.raises(PermissionError): fm.validate(tmp_path/"outside")

def test_critical_action_requires_specific_approval():
 calls=[]; p=PermissionEngine(lambda action,target,risk: calls.append((action,target)) or False)
 assert not p.authorize("submit",Risk.CRITICAL,"https://example.test")
 assert calls==[("submit","https://example.test")]
 assert p.authorize("inspect",Risk.READ_ONLY)
