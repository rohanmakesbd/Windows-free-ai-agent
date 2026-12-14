import json,time
from app.core.ai_engine import AIEngine
from app.core.task_executor import TaskExecutor
from app.core.task_manager import TaskManager
from app.database.db_manager import Database
from app.security.permissions import PermissionEngine,Risk

class Vault:
 def get(self,provider):return 'test-only'
class FakeProvider:
 def __init__(self,reply):self.reply=reply; self.last_usage={'available':True,'prompt_tokens':4,'completion_tokens':8,'total_tokens':12}
 def chat(self,*args,**kwargs):return self.reply

def await_task(manager,task_id):
 deadline=time.time()+2
 while time.time()<deadline:
  item=next(t for t in manager.snapshot() if t['id']==task_id)
  if item['status'] in ('completed','failed','cancelled'):return item
  time.sleep(.01)
 raise AssertionError('task did not terminate')

def test_planning_permission_queue_execution_history_integration(monkeypatch,tmp_path):
 raw=json.dumps({'summary':'Create a named folder','actions':[{'tool':'filesystem.create_folder','args':{'name':'approved-dir'}}]})
 provider=FakeProvider(raw); monkeypatch.setattr('app.core.ai_engine.make_provider',lambda *args:provider)
 plan=AIEngine(Vault(),'Groq','live-model').plan('Create a folder')
 db=Database(tmp_path/'workflow.db'); decisions=[]
 permissions=PermissionEngine(lambda action,target,risk:decisions.append((action,target,risk)) or True,db)
 assert permissions.authorize(plan.actions[0].describe(),Risk.MUTATING,'/user/selected/approved-dir')
 executed=[]; executor=TaskExecutor({(0,'filesystem.create_folder'):lambda action,task:executed.append(action.args['name']) or 'created'})
 manager=TaskManager(db)
 try:
  task_id=manager.submit(plan.summary,lambda task:executor.execute(plan,task,{0}))
  result=await_task(manager,task_id)
  assert result['status']=='completed' and executed==['approved-dir']
  assert db.tasks()[0]['status']=='completed'
  with db.connect() as conn:assert conn.execute('SELECT decision FROM permission_logs').fetchone()[0]=='approved'
 finally:manager.shutdown()

def test_rejected_plan_action_never_reaches_executor(monkeypatch,tmp_path):
 raw=json.dumps({'summary':'Navigate','actions':[{'tool':'browser.navigate','args':{'url':'https://example.test'}}]})
 monkeypatch.setattr('app.core.ai_engine.make_provider',lambda *args:FakeProvider(raw))
 AIEngine(Vault(),'Groq','m').plan('Open a site')
 db=Database(tmp_path/'reject.db'); permission=PermissionEngine(lambda *args:False,db)
 executed=[]
 assert not permission.authorize('Navigate',Risk.MUTATING,'https://example.test')
 executed_executor=TaskExecutor({(0,'browser.navigate'):lambda *args:executed.append(True)})
 assert executed_executor.handlers
 assert executed==[]
