"""Small local task queue. Executors must be trusted application callables, never model code."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Event, RLock
from uuid import uuid4
from app.core.task_executor import TaskPartialCancellation

@dataclass
class Task:
    id: str
    title: str
    status: str = "pending"
    result: str = ""
    error: str = ""
    cancel_event: Event = field(default_factory=Event, repr=False)
    pause_event: Event = field(default_factory=Event, repr=False)
    def checkpoint(self):
        if self.cancel_event.is_set(): raise InterruptedError("Task cancelled")
        self.pause_event.wait()
        if self.cancel_event.is_set(): raise InterruptedError("Task cancelled")

class TaskManager:
    def __init__(self, database, max_workers=1, on_update=None):
        self.db=database; self.on_update=on_update; self.pool=ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="rohan-task"); self.tasks={}; self.lock=RLock()
    def _status(self,task,status,details=""):
        task.status=status; persisted=True
        try:self.db.update_task(task.id,status,details)
        except Exception as exc:
            persisted=False; task.status="failed"; task.error=f"Could not persist task status ({type(exc).__name__}); automation will not start or its outcome may be unrecorded."
        if self.on_update:
            try:self.on_update(task.id,task.status)
            except Exception:pass
        return persisted
    def submit(self, title, executor):
        if not callable(executor): raise TypeError("Task execution must be an application-controlled callable")
        task=Task(str(uuid4()),title[:200]); task.pause_event.set()
        with self.lock: self.tasks[task.id]=task
        self.db.create_task(task.id,task.title,"pending")
        self.pool.submit(self._run,task,executor)
        return task.id
    def _run(self,task,executor):
        if task.cancel_event.is_set():
            self._status(task,"cancelled","Cancelled before task began")
            return
        if not self._status(task,"running"):return
        try:
            task.checkpoint()
            result=executor(task)
            task.result=str(result or ""); self._status(task,"completed",task.result)
        except TaskPartialCancellation as exc:
            task.error=str(exc)[:1000]; task.result=task.error; self._status(task,"cancelled",task.error)
        except InterruptedError as exc:
            task.error=str(exc); self._status(task,"cancelled",task.error)
        except Exception as exc:
            if task.cancel_event.is_set():
                task.error="Cancelled while an operation was unwinding"; self._status(task,"cancelled",task.error)
            else:
                task.error=f"{type(exc).__name__}: {exc}"[:1000]; self._status(task,"failed",task.error)
    def cancel_all(self):
        with self.lock: active=[t.id for t in self.tasks.values() if t.status in ("pending","running","paused")]
        for task_id in active:self.cancel(task_id)
        return len(active)
    def cancel(self,task_id):
        task=self.tasks[task_id]; task.cancel_event.set(); task.pause_event.set()
    def pause(self,task_id):
        task=self.tasks[task_id]
        if task.status=="running": task.pause_event.clear(); self._status(task,"paused")
    def resume(self,task_id):
        task=self.tasks[task_id]
        if task.status=="paused": self._status(task,"running"); task.pause_event.set()
    def snapshot(self):
        with self.lock:return [{"id":t.id,"title":t.title,"status":t.status,"result":t.result,"error":t.error} for t in self.tasks.values()]
    def shutdown(self):
        with self.lock: active=list(self.tasks.values())
        for task in active:
            if task.status=="pending":
                task.cancel_event.set(); self._status(task,"cancelled","Application shutdown before task started")
            elif task.status in ("running","paused"):self.cancel(task.id)
        self.pool.shutdown(wait=False,cancel_futures=True)
