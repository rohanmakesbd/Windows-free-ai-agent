import json
import pytest
from app.core.command_parser import parse_plan
from app.core.task_executor import TaskExecutor,TaskExecutionError,TaskPartialCancellation
from threading import Event

class Task:
 def checkpoint(self):pass

def test_requires_explicit_approval_for_every_action():
 plan=parse_plan(json.dumps({'summary':'two reads','actions':[{'tool':'browser.read','args':{}},{'tool':'browser.read','args':{}}]}))
 calls=[]; executor=TaskExecutor({'browser.read':lambda action,task:calls.append(action.tool) or 'read'})
 with pytest.raises(TaskExecutionError):executor.execute(plan,Task(),{0})
 assert calls==[]

def test_same_tool_actions_keep_separate_arguments_and_handlers():
 plan=parse_plan(json.dumps({'summary':'two sites','actions':[{'tool':'browser.navigate','args':{'url':'https://a.test'}},{'tool':'browser.navigate','args':{'url':'https://b.test'}}]}))
 seen=[]; handlers={(0,'browser.navigate'):lambda action,task:seen.append('first'),(1,'browser.navigate'):lambda action,task:seen.append('second')}
 TaskExecutor(handlers).execute(plan,Task(),{0,1})
 assert seen==['first','second']

def test_cancellation_between_actions_reports_partial_completion():
 plan=parse_plan(json.dumps({'summary':'two reads','actions':[{'tool':'browser.read','args':{}},{'tool':'browser.read','args':{}}]}))
 class CancellingTask:
  cancel_event=Event()
  def checkpoint(self):
   if self.cancel_event.is_set():raise InterruptedError('cancelled')
 task=CancellingTask(); seen=[]
 def first(action,task):seen.append('first'); task.cancel_event.set(); return 'first completed'
 runner=TaskExecutor({(0,'browser.read'):first,(1,'browser.read'):lambda *args:seen.append('second')})
 with pytest.raises(TaskPartialCancellation,match='first completed'):runner.execute(plan,task,{0,1})
 assert seen==['first']

def test_only_registered_handler_is_dispatched():
 plan=parse_plan(json.dumps({'summary':'read','actions':[{'tool':'browser.read','args':{}}]}))
 assert TaskExecutor({'browser.read':lambda action,task:'page text'}).execute(plan,Task(),{0})=='page text'
