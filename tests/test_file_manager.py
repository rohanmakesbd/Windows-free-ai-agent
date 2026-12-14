import pytest
from app.automation.file_manager import SafeFileManager

def test_create_copy_move_rename_and_no_overwrite(tmp_path):
 root=tmp_path/'allowed'; root.mkdir(); fm=SafeFileManager([root])
 src=fm.create_file(root/'a.txt','hello'); assert src.read_text()=='hello'
 existing=root/'a.txt'
 with pytest.raises(FileExistsError):fm.create_file(existing,'destroy existing')
 assert existing.read_text()=='hello'
 copy=fm.copy_file(src,root/'copy.txt'); assert copy.read_text()=='hello'
 with pytest.raises(FileExistsError):fm.copy_file(src,copy)
 assert copy.read_text()=='hello'
 moved=fm.move_file(copy,root/'moved.txt'); assert moved.read_text()=='hello' and not copy.exists()
 renamed=fm.rename_file(moved,'final.txt'); assert renamed.read_text()=='hello' and not moved.exists()

def test_search_info_scope_and_file_only_mutations(tmp_path):
 root=tmp_path/'allowed'; root.mkdir(); outside=tmp_path/'outside'; outside.mkdir(); fm=SafeFileManager([root])
 fm.create_file(root/'hello-notes.txt','private text')
 fm.create_folder(root/'hello-folder')
 result=fm.search(root,'hello',kind='all')
 assert len(result['matches'])==2 and all('private text' not in path for path in result['matches'])
 assert fm.info(root/'hello-notes.txt')['size']==12
 with pytest.raises(PermissionError):fm.info(outside)
 with pytest.raises(FileNotFoundError):fm.copy_file(root/'hello-folder',root/'folder-copy')

def test_failed_copy_does_not_remove_preexisting_destination(tmp_path):
 root=tmp_path/'allowed'; root.mkdir(); fm=SafeFileManager([root])
 src=root/'source'; dst=root/'destination'; src.write_text('source'); dst.write_text('valuable')
 with pytest.raises(FileExistsError):fm.copy_file(src,dst)
 assert dst.read_text()=='valuable' and src.read_text()=='source'
