import json
import pytest
from app.core.command_parser import parse_plan,PlanValidationError

def parse(action):return parse_plan(json.dumps({'summary':'Test plan','actions':[action]}))

def test_allowlisted_navigation_and_simple_folder():
 plan=parse({'tool':'browser.navigate','args':{'url':'https://example.test/path'}})
 assert plan.actions[0].tool=='browser.navigate'
 folder=parse({'tool':'filesystem.create_folder','args':{'name':'New folder'}})
 assert folder.actions[0].args['name']=='New folder'

def test_desktop_tools_are_strictly_allowlisted():
 assert parse({'tool':'desktop.app.launch','args':{'name':'Notepad'}}).actions[0].tool=='desktop.app.launch'
 assert parse({'tool':'desktop.window.close','args':{}}).actions[0].tool=='desktop.window.close'
 assert parse({'tool':'desktop.shortcut','args':{'name':'save'}}).actions[0].tool=='desktop.shortcut'
 assert parse({'tool':'desktop.type_text','args':{'text':'বাংলা test'}}).actions[0].tool=='desktop.type_text'
 with pytest.raises(PlanValidationError):parse({'tool':'desktop.shortcut','args':{'name':'win+r'}})
 with pytest.raises(PlanValidationError):parse({'tool':'desktop.app.launch','args':{'name':'C:/malware.exe'}})
 with pytest.raises(PlanValidationError):parse({'tool':'desktop.type_text','args':{'text':'x'*501}})

def test_safe_file_actions_require_user_selected_paths():
 actions=[
  {'tool':'filesystem.search','args':{'query':'invoice','kind':'file'}},
  {'tool':'filesystem.info','args':{}},
  {'tool':'filesystem.create_file','args':{'name':'notes.txt','content':'hello'}},
  {'tool':'filesystem.rename_file','args':{'new_name':'renamed.txt'}},
  {'tool':'filesystem.copy_file','args':{}},
  {'tool':'filesystem.move_file','args':{}},
 ]
 for action in actions:assert parse(action).actions[0].tool==action['tool']
 with pytest.raises(PlanValidationError):parse({'tool':'filesystem.info','args':{'path':'C:/private'}})
 with pytest.raises(PlanValidationError):parse({'tool':'filesystem.create_file','args':{'name':'../secret.txt','content':'x'}})
 with pytest.raises(PlanValidationError):parse({'tool':'filesystem.create_file','args':{'name':'CON.txt','content':'x'}})
 with pytest.raises(PlanValidationError):parse({'tool':'filesystem.search','args':{'query':'x','kind':'folder','root':'C:/'}})

def test_reject_arbitrary_tools_credentials_and_path_traversal():
 with pytest.raises(PlanValidationError):parse({'tool':'shell.exec','args':{'command':'whoami'}})
 with pytest.raises(PlanValidationError):parse({'tool':'browser.navigate','args':{'url':'https://u:p@example.test'}})
 with pytest.raises(PlanValidationError):parse({'tool':'browser.navigate','args':{'url':'https://example.test\nHost: evil'}})
 with pytest.raises(PlanValidationError):parse({'tool':'filesystem.create_folder','args':{'name':'../escape'}})

def test_reject_extra_fields_and_model_supplied_screenshot_destination():
 with pytest.raises(PlanValidationError):parse({'tool':'desktop.screenshot','args':{'destination':'C:/private.png'}})
 with pytest.raises(PlanValidationError):parse_plan('{"summary":"ok","actions":[],"run":"rm"}')

def test_empty_plan_is_safe_non_execution():
 plan=parse_plan('{"summary":"Unsupported request","actions":[]}')
 assert not plan.actions

def test_unknown_action_and_wrong_tool_type_are_rejected():
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.window.maximize','args':{}})
    with pytest.raises(PlanValidationError):parse({'tool':['desktop.window.close'],'args':{}})
    with pytest.raises(PlanValidationError):parse({'tool':None,'args':{}})
    with pytest.raises(PlanValidationError):parse({'tool':{'name':'close'},'args':{}})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.window.close','args':[]})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.window.close','args':None})

def test_missing_and_extra_fields_are_rejected():
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.shortcut'})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.shortcut','args':{},'note':'x'})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.type_text','args':{}})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.type_text','args':{'text':'hi','window':1}})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.window.close','args':{'hwnd':12}})
    with pytest.raises(PlanValidationError):parse({'tool':'filesystem.search','args':{'query':'x'}})

def test_wrong_data_types_are_rejected():
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.type_text','args':{'text':123}})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.type_text','args':{'text':['a']}})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.shortcut','args':{'name':['copy']}})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.shortcut','args':{'name':3}})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.app.launch','args':{'name':5}})
    with pytest.raises(PlanValidationError):parse({'tool':'filesystem.search','args':{'query':7,'kind':'all'}})
    with pytest.raises(PlanValidationError):parse({'tool':'filesystem.search','args':{'query':'x','kind':['all']}})
    with pytest.raises(PlanValidationError):parse({'tool':'filesystem.create_file','args':{'name':'a.txt','content':42}})
    with pytest.raises(PlanValidationError):parse_plan(json.dumps({'summary':'s','actions':True}))
    with pytest.raises(PlanValidationError):parse_plan(json.dumps({'summary':7,'actions':[]}))

def test_window_actions_never_accept_model_supplied_identities():
    # The model may not choose which window to act on; the user selects it in the UI.
    for tool in ('desktop.window.focus','desktop.window.close'):
        assert parse({'tool':tool,'args':{}}).actions[0].args=={}
        for injected in ({'hwnd':1},{'pid':2},{'title':'x'},{'handle':1,'pid':2,'title':'x'}):
            with pytest.raises(PlanValidationError):parse({'tool':tool,'args':injected})
    with pytest.raises(PlanValidationError):parse({'tool':'desktop.shortcut','args':{'name':'copy','hwnd':4}})

def test_unauthorized_tools_and_process_control_are_rejected():
    for tool in ('shell.exec','python.eval','desktop.process.kill','desktop.process.start',
                 'desktop.window.minimize','desktop.mouse.drag','desktop.keyboard.raw',
                 'filesystem.delete','filesystem.overwrite','browser.submit_form'):
        with pytest.raises(PlanValidationError):parse({'tool':tool,'args':{}})
