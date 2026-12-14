from threading import Event
from app.database.db_manager import Database
from app.core.task_manager import TaskManager

def wait(manager, task_id, status):
    import time
    deadline=time.time()+2
    while time.time()<deadline:
        if next(t for t in manager.snapshot() if t['id']==task_id)['status']==status:return
        time.sleep(.01)
    raise AssertionError(f"task did not reach {status}")

def test_database_status_failure_blocks_action_start():
    class BrokenDB:
        def create_task(self,*args):pass
        def update_task(self,*args):raise OSError('disk unavailable')
    manager=TaskManager(BrokenDB()); called=[]
    try:
        tid=manager.submit('must not run',lambda task:called.append(True)); wait(manager,tid,'failed')
        assert called==[]
        assert 'Could not persist' in next(t for t in manager.snapshot() if t['id']==tid)['error']
    finally:manager.shutdown()

def test_task_success_and_failure_persisted(tmp_path):
    db=Database(tmp_path/'tasks.db'); manager=TaskManager(db)
    try:
        good=manager.submit('good',lambda task:'done'); wait(manager,good,'completed')
        bad=manager.submit('bad',lambda task:(_ for _ in ()).throw(ValueError('expected'))); wait(manager,bad,'failed')
        assert {x['status'] for x in db.tasks()} >= {'completed','failed'}
        assert next(t for t in manager.snapshot() if t['id']==bad)['error'].startswith('ValueError')
    finally: manager.shutdown()

def test_cancelled_queued_task_never_starts_executor(tmp_path):
    db=Database(tmp_path/'tasks.db'); manager=TaskManager(db); entered=Event(); release=Event(); called=[]
    def blocking(task): entered.set(); release.wait(1); return 'released'
    try:
        manager.submit('blocker',blocking); assert entered.wait(1)
        second=manager.submit('cancel before start',lambda task:called.append(True))
        manager.cancel(second); release.set(); wait(manager,second,'cancelled')
        assert not called
    finally: release.set(); manager.shutdown()

def test_cancel_all_signals_every_active_task(tmp_path):
    db=Database(tmp_path/'tasks.db'); manager=TaskManager(db); release=Event(); started=Event()
    def waiting(task):started.set(); release.wait(1); task.checkpoint()
    try:
        task_id=manager.submit('wait',waiting); assert started.wait(1)
        assert manager.cancel_all()==1; wait(manager,task_id,'cancelled')
    finally:release.set(); manager.shutdown()

def test_cancelled_operation_error_is_not_misreported_as_failure(tmp_path):
    db=Database(tmp_path/'tasks.db'); manager=TaskManager(db); entered=Event(); release=Event()
    def blocking(task):
        entered.set(); release.wait(1); raise TimeoutError('operation ended after cancel')
    try:
        tid=manager.submit('cancel in flight',blocking); assert entered.wait(1); manager.cancel(tid); release.set(); wait(manager,tid,'cancelled')
    finally:release.set(); manager.shutdown()

def test_shutdown_marks_queued_tasks_cancelled(tmp_path):
    db=Database(tmp_path/'tasks.db'); manager=TaskManager(db); entered=Event(); release=Event()
    manager.submit('block',lambda task:(entered.set(),release.wait(1),'done')[-1]); assert entered.wait(1)
    second=manager.submit('queued',lambda task:'should not run')
    manager.shutdown(); release.set(); wait(manager,second,'cancelled')
    assert next(row for row in db.tasks() if row['id']==second)['status']=='cancelled'

def test_pause_resume_and_cancel(tmp_path):
    import time
    db=Database(tmp_path/'tasks.db'); manager=TaskManager(db); started=Event()
    def work(task):
        started.set()
        for _ in range(100): task.checkpoint(); time.sleep(.002)
        return 'ok'
    try:
        tid=manager.submit('controlled',work); assert started.wait(1); manager.pause(tid); time.sleep(.03)
        assert next(t for t in manager.snapshot() if t['id']==tid)['status']=='paused'
        manager.resume(tid); manager.cancel(tid); wait(manager,tid,'cancelled')
    finally: manager.shutdown()
