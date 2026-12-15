import sys
import json
from app.database.db_manager import Database
from app.security.credential_manager import CredentialManager
from app.core.ai_engine import AIEngine, SYSTEM
from app.core.usage import rough_token_estimate
from app.providers.catalog import CONFIGS
from app.core.task_manager import TaskManager
from app.core.command_parser import parse_plan
from app.core.task_executor import TaskExecutor
from app.core.window_binding import bind_window_actions, make_window_preconditions, WINDOW_TOOLS
from app.security.permissions import PermissionEngine, Risk
from app.automation.file_manager import SafeFileManager
from app.voice.voice_manager import OfflineVoice
from threading import Event
from queue import Queue, Empty
from app.automation.browser import BrowserAutomation
from app.automation.desktop import DesktopAutomation, SHORTCUTS
from app.automation.application_launcher import ApplicationLauncher
from app.automation.window_manager import WindowManager
from datetime import datetime
from app.utils.paths import data_dir
from app import version as app_version
from app.updater import UpdateEngine, running_mode
from app.ui.window_geometry import DEFAULT_WINDOW_SIZE, MIN_WINDOW_SIZE, resolve_geometry

_QT_IMPORT_ERROR=None
try:
 from PySide6.QtCore import QThread, Signal, QObject, Qt, QSettings, QRect, QTimer
 from PySide6.QtGui import QPixmap, QGuiApplication
 from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QHBoxLayout,QVBoxLayout,QListWidget,QStackedWidget,QLabel,QPushButton,QLineEdit,QTextEdit,QComboBox,QMessageBox,QInputDialog,QListWidgetItem,QFileDialog,QCheckBox)
except ImportError as exc:
 QMainWindow=None
 _QT_IMPORT_ERROR=str(exc)

if QMainWindow:
 class TaskEventBridge(QObject):
  changed=Signal(str,str)
 class Worker(QThread):
  done=Signal(str); failed=Signal(str)
  def __init__(self, callback): super().__init__(); self.callback=callback; self.cancel_requested=Event()
  def cancel(self):self.cancel_requested.set(); self.requestInterruption()
  def run(self):
   try:
    result=self.callback()
    if not self.cancel_requested.is_set():self.done.emit(result)
   except Exception as e:
    if not self.cancel_requested.is_set():self.failed.emit(str(e))

 class BrowserThread(QThread):
  status=Signal(str); failed=Signal(str)
  def __init__(self): super().__init__(); self.commands=Queue(); self.stop_requested=Event()
  def submit(self,operation,value="",wait=False,timeout=25):
   if not self.isRunning(): self.start()
   if not wait:self.commands.put((operation,value,None,None)); return None
   completed=Event(); response={}; self.commands.put((operation,value,completed,response))
   if not completed.wait(timeout):raise TimeoutError("Browser operation timed out; stop was requested but Playwright may still be unwinding")
   if "error" in response:raise RuntimeError(response["error"])
   return response.get("value","")
  def run(self):
   browser=BrowserAutomation(); launched=False
   while not self.stop_requested.is_set():
    try: operation,value,completed,response=self.commands.get(timeout=.2)
    except Empty: continue
    if operation=="shutdown":break
    try:
     if operation=="close":
      browser.close(); browser=BrowserAutomation(); launched=False; result="Isolated browser closed."
     elif operation=="launch":
      if not launched: browser.launch(data_dir()/"browser_profiles"/"isolated"); launched=True
      result="Isolated browser launched. Sign-in remains user-controlled."
     elif operation=="navigate":
      if not launched: raise RuntimeError("Launch isolated browser first")
      browser.open_url(value); result="Page opened in isolated profile."
     elif operation=="read":result=browser.read_text()
     else:raise ValueError("Unsupported browser operation")
     if completed:response["value"]=result; completed.set()
     elif operation=="read":self.status.emit("PAGE_TEXT:"+result)
     else:self.status.emit(result)
    except Exception as exc:
     message=f"Browser action failed ({type(exc).__name__}); check URL, browser installation, and page state."
     # Keep the exception text when it is one of our own validated messages (no secrets).
     if isinstance(exc,(ValueError,RuntimeError,TimeoutError)) and str(exc):message+=f" Detail: {str(exc)[:300]}"
     if completed:response["error"]=message; completed.set()
     else:self.failed.emit(message)
   try:browser.close()
   except Exception:pass
   while True:
    try:_,_,pending_event,pending_response=self.commands.get_nowait()
    except Empty:break
    if pending_event:pending_response["error"]="Browser service is shutting down"; pending_event.set()

 def _wrapped_label(text):
  # Long explanatory labels must wrap.  An unwrapped QLabel reports its
  # full single-line text width as its minimum width, and the widest page
  # in the QStackedWidget then forces the whole window wider than half a
  # typical screen -- which is why Windows Snap used to maximise instead.
  label=QLabel(text); label.setWordWrap(True); return label

 class MainWindow(QMainWindow):
  def __init__(self):
   super().__init__(); self.db=Database();
   try:stored_apps=json.loads(self.db.setting("allowed_apps","{}"))
   except (ValueError,TypeError):stored_apps={}
   self.application_launcher=ApplicationLauncher(stored_apps if isinstance(stored_apps,dict) else {}); self.window_manager=WindowManager(); self.task_events=TaskEventBridge(self); self.task_events.changed.connect(self.on_task_changed); self.task_manager=TaskManager(self.db,on_update=self.task_events.changed.emit); self._workers=[]; self._listen_cancel=Event(); self._speak_cancel=Event(); self.voice_engine=OfflineVoice(); self.browser_thread=BrowserThread(); self._update_engine=None; self._update_cancel=Event(); self.setWindowTitle("ROHAN DESKTOP AI"); self.setMinimumSize(MIN_WINDOW_SIZE[0],MIN_WINDOW_SIZE[1])
   # No blind resize here: the size/position is chosen once, after every
   # page is built, by _restore_window_geometry() (real screen geometry,
   # saved-geometry validation, centred default).  Resizing before the
   # layouts exist let the widest page dictate the window size at show().
   self.setStyleSheet("QMainWindow,QWidget{background:#111827;color:#e5e7eb;font:14px 'Segoe UI'} QListWidget{background:#0b1220;border:0;padding:8px} QListWidget::item{padding:12px;border-radius:6px} QListWidget::item:selected{background:#2563eb} QPushButton{background:#2563eb;border:0;padding:9px 14px;border-radius:6px} QLineEdit,QTextEdit,QComboBox{background:#1f2937;border:1px solid #374151;padding:8px;border-radius:5px}")
   root=QHBoxLayout(); shell=QWidget(); shell.setLayout(root); self.setCentralWidget(shell)
   self.nav=QListWidget(); self.nav.setFixedWidth(190); self.pages=QStackedWidget(); root.addWidget(self.nav); root.addWidget(self.pages,1)
   for name,builder in [("Dashboard",self.dashboard),("AI Chat",self.chat),("API Manager",self.api_manager),("Models",self.models),("Tasks",self.tasks),("Permissions",self.permissions),("Voice",self.voice),("Desktop Control",self.desktop),("Browser",self.browser),("Update Center",self.update_center),("History & Settings",self.settings)]:
    self.nav.addItem(name); self.pages.addWidget(builder())
   self.nav.currentRowChanged.connect(self.pages.setCurrentIndex); self.nav.setCurrentRow(0)
   self._restore_window_geometry()
  def _window_settings(self):
   # One QSettings location for the saved main-window geometry/state.
   # It holds only the window rectangle/state -- never user data or keys.
   return QSettings("RohanMakesBD", "ROHAN DESKTOP AI")
  def _available_screen_rects(self):
   # Available geometry (screen minus taskbar/dock) of every connected
   # screen as plain (x, y, width, height) tuples, primary screen first.
   screens=QGuiApplication.screens()
   primary=QGuiApplication.primaryScreen()
   ordered=([primary] if primary is not None else [])+[s for s in screens if s is not primary]
   rects=[]
   for screen in ordered:
    if screen is None: continue
    geometry=screen.availableGeometry(); rects.append((geometry.x(),geometry.y(),geometry.width(),geometry.height()))
   return rects
  def _restore_window_geometry(self):
   """
   Choose the startup size/position before the window is shown.

   If geometry saved on a previous close still fits a currently connected
   screen it is kept exactly as the user left it (including a maximised
   or snapped-half-screen rectangle).  If it is stale -- a different
   monitor, a changed resolution/scaling, or a corrupt value -- it is
   NOT applied blindly: the pure helpers in app.ui.window_geometry clamp
   it back on-screen, or fall back to a centred default on the primary
   screen.  Either way the title bar is always on-screen at launch.
   """
   self.setMinimumSize(MIN_WINDOW_SIZE[0],MIN_WINDOW_SIZE[1])
   rects=self._available_screen_rects()
   if not rects:
    self.resize(MIN_WINDOW_SIZE[0],MIN_WINDOW_SIZE[1]); return
   saved_rect=None; restored=False
   try:
    saved=self._window_settings().value("mainWindowGeometry")
    if saved:
     restored=self.restoreGeometry(saved)
     if restored:
      frame=self.frameGeometry(); saved_rect=(frame.x(),frame.y(),frame.width(),frame.height())
   except Exception:
    restored=False; saved_rect=None
   resolved=resolve_geometry(saved_rect,rects,minimum=MIN_WINDOW_SIZE,preferred=DEFAULT_WINDOW_SIZE)
   if not restored or resolved!=saved_rect:
    # Drop any stale maximised/minimised state carried in the saved blob
    # so the corrected rectangle is what actually appears.
    self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMaximized & ~Qt.WindowState.WindowMinimized)
    self.setGeometry(QRect(*resolved))
   elif self.isMinimized():
    self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
  def _save_window_geometry(self):
   # Best-effort only: a settings failure must never block closing the app.
   # The blob saved here is validated against the screens connected at the
   # next launch before it is applied (see _restore_window_geometry).
   try:
    settings=self._window_settings(); settings.setValue("mainWindowGeometry",self.saveGeometry()); settings.sync()
   except Exception:
    pass
  def start_worker(self, callback, on_done, on_error):
   worker=Worker(callback); self._workers.append(worker)
   worker.done.connect(on_done); worker.failed.connect(on_error)
   worker.finished.connect(lambda w=worker:self._workers.remove(w) if w in self._workers else None)
   worker.start(); return worker
  def page(self,title):
   w=QWidget(); l=QVBoxLayout(w); h=QLabel(title); h.setStyleSheet("font-size:24px;font-weight:600"); l.addWidget(h); return w,l
  def dashboard(self):
   w,l=self.page("ROHAN DESKTOP AI"); l.addWidget(QLabel("Local-first desktop assistant · No hosted backend")); l.addWidget(QLabel("Database: Local SQLite · Telemetry: Disabled"));
   for n in CONFIGS: l.addWidget(QLabel(f"{n}: credential {'configured' if self._credential_exists(n) else 'not configured'}"))
   return w
  def _credential_exists(self,n):
   try:return bool(CredentialManager().get(n))
   except Exception:return False
  def api_manager(self):
   w,l=self.page("Provider API Manager"); self.provider=QComboBox(); self.provider.addItems(CONFIGS); l.addWidget(self.provider)
   l.addWidget(QLabel("Credential vault: "+CredentialManager.describe_backend()))
   add=QPushButton("Add / replace API key"); rem=QPushButton("Remove API key"); test=QPushButton("Test connection"); usage=QPushButton("Refresh local usage totals"); self.usage_status=_wrapped_label("Successful requests are counted locally. Provider-reported tokens and rough estimates are kept separate."); status=_wrapped_label("Credentials are stored only in the OS credential vault. Provider free quotas/charges vary; verify the provider's current terms before use.")
   l.addWidget(add); l.addWidget(rem); l.addWidget(test); l.addWidget(status); l.addWidget(usage); l.addWidget(self.usage_status); self.refresh_usage()
   add.clicked.connect(lambda:self.add_key(status)); rem.clicked.connect(lambda:self.remove_key(status)); test.clicked.connect(lambda:self.test_provider(status)); usage.clicked.connect(self.refresh_usage)
   return w
  def refresh_usage(self):
   if not hasattr(self,"usage_status"):return
   rows=self.db.usage()
   self.usage_status.setText("Successful chat/plan requests: "+(" · ".join(f"{r['provider']}: {r['requests']} requests, {r['reported_tokens']} provider-reported tokens, ~{r['estimated_tokens']} rough estimate" for r in rows) if rows else "no chat requests yet"))
  def add_key(self,status):
   value,ok=QInputDialog.getText(self,"Add API key","Paste provider API key:",QLineEdit.Password)
   if ok and value:
    try: CredentialManager().save(self.provider.currentText(),value); status.setText("Saved securely. Key is not displayed or logged.")
    except Exception as e: status.setText(str(e))
  def remove_key(self,status):
   try: CredentialManager().delete(self.provider.currentText()); status.setText("Credential removed from OS vault.")
   except Exception as e: status.setText(str(e))
  def test_provider(self,status):
   name=self.provider.currentText(); status.setText("Testing model-list endpoint…")
   self.start_worker(lambda:", ".join(AIEngine(CredentialManager(),name).list_models()[:8]) or "Connected; provider returned no models",lambda x:status.setText("Connection successful. Models: "+x),lambda x:status.setText("Connection failed: "+x))
  def models(self):
   w,l=self.page("Model Manager"); l.addWidget(_wrapped_label("Model catalog comes from selected provider API; chosen model stored locally.")); self.model_provider=QComboBox(); self.model_provider.addItems(CONFIGS); l.addWidget(self.model_provider)
   self.model_status=_wrapped_label("No model list loaded this session. Default: "+self.db.setting("default_provider","Groq")+" / "+(self.db.setting("default_model","") or "(provider default)")); l.addWidget(self.model_status)
   btn=QPushButton("Fetch models"); self.model_list=QListWidget(); save=QPushButton("Set selected default")
   l.addWidget(btn); l.addWidget(self.model_list); l.addWidget(save)
   btn.clicked.connect(self.fetch_models); save.clicked.connect(self.save_model); return w
  def fetch_models(self):
   name=self.model_provider.currentText(); self.model_status.setText(f"Fetching model list from {name}…")
   self.start_worker(lambda:"\n".join(AIEngine(CredentialManager(),name).list_models()),lambda text:self.models_loaded(text,name),lambda e:self.model_failed(e,name))
  def models_loaded(self,text,provider):
   self.model_list.clear(); self.model_list.addItems(text.splitlines())
   self.model_status.setText(f"{provider}: {self.model_list.count()} model(s) returned. Provider list may change; not a free-tier guarantee." if text else f"{provider} returned no models.")
  def model_failed(self,error,provider):
   self.model_status.setText("Model list failed: "+error)
   QMessageBox.warning(self,"Model list",error)
  def save_model(self):
   item=self.model_list.currentItem()
   if item:
    provider=self.model_provider.currentText(); self.db.set_setting("default_model",item.text()); self.db.set_setting("default_provider",provider)
    self.model_status.setText(f"Saved default: {provider} / {item.text()}")
  def chat(self):
   w,l=self.page("AI Chat"); l.addWidget(_wrapped_label("Privacy: when you send, your prompt and recent conversation context go to the selected AI provider over HTTPS. No local files are attached automatically.")); self.chatlog=QTextEdit(); self.chatlog.setReadOnly(True); self.chat_input=QLineEdit(); self.chat_input.setPlaceholderText("বাংলা বা English-এ লিখুন…")
   send=QPushButton("Send chat"); plan=QPushButton("Plan local actions…"); self.plan_button=plan; clear=QPushButton("Clear conversation history"); l.addWidget(self.chatlog,1); l.addWidget(self.chat_input); l.addWidget(send); l.addWidget(plan); l.addWidget(clear)
   self.chat_status=_wrapped_label(""); l.addWidget(self.chat_status); send.clicked.connect(self.send_chat); plan.clicked.connect(self.plan_command); self.chat_input.returnPressed.connect(self.send_chat); clear.clicked.connect(self.confirm_clear_history)
   for m in self.db.messages(): self.chatlog.append(m["role"].title()+": "+m["content"])
   return w
  def send_chat(self):
   text=self.chat_input.text().strip()
   if not text:return
   if getattr(self,"_chat_busy",False):
    self.chat_status.setText("A chat request is already in progress; wait for it to finish or use Emergency Stop.")
    return
   self._chat_busy=True
   name=self.db.setting("default_provider","Groq"); model=self.db.setting("default_model","") or None
   if name not in CONFIGS:name="Groq"
   self.db.add_message("user",text); self.chatlog.append("You: "+text); self.chat_input.clear()
   try:engine=AIEngine(CredentialManager(),name,model)
   except Exception as exc:self._chat_busy=False; self.chat_status.setText("Provider setup error: "+str(exc)); return
   messages=self.db.messages()
   prompt_text=SYSTEM+"".join(m["content"] for m in messages)
   self.chat_status.setText("Waiting for "+name+"…")
   self.start_worker(lambda:engine.chat(messages),lambda reply:self.chat_reply(reply,name,engine.last_usage,prompt_text),lambda error:self.handle_chat_failure(error,name,messages,prompt_text))
  def plan_command(self):
   command=self.chat_input.text().strip()
   if not command:return
   provider=self.db.setting("default_provider","Groq"); model=self.db.setting("default_model","") or None
   if provider not in CONFIGS:provider="Groq"
   try:engine=AIEngine(CredentialManager(),provider,model)
   except Exception as exc:QMessageBox.warning(self,"Provider setup",str(exc)); return
   if hasattr(self,"plan_button"):self.plan_button.setEnabled(False)
   self.statusBar().showMessage("Preparing a structured proposal; no action is executing.")
   self.start_worker(lambda:json.dumps(engine.plan(command).to_dict(),ensure_ascii=False),lambda raw:self.review_plan(raw,command,provider,engine),lambda error:self.plan_failed(error,command,provider,engine))
  def prepare_plan_action(self,action):
   from pathlib import Path
   tool=action.tool
   if tool=="desktop.app.launch":
    names=list(self.application_launcher.list_allowed())
    if not names:raise RuntimeError("No applications are allowlisted. Add an executable in Desktop Control first.")
    name,ok=QInputDialog.getItem(self,"Choose allowlisted app","Model request must select an existing allowlist entry:",names,0,False)
    if not ok:return None,""
    return {"name":name,"path":self.application_launcher.list_allowed()[name]},f"Launch user-allowlisted application: {name} ({self.application_launcher.list_allowed()[name]})"
   if tool=="desktop.window.list":return {},"List visible window titles/process IDs locally; no input is sent."
   if tool in WINDOW_TOOLS:
    identity=self.selected_window_safe().identity()
    if identity.process_id==0:raise RuntimeError("The selected window has no process identity; choose another window")
    if tool.endswith("close"):verb="Gracefully close"
    elif tool.endswith("focus"):verb="Focus"
    else:verb="Act on"
    return {"window":identity},f"{verb} window {identity.describe()}"
   if tool in ("filesystem.create_folder","filesystem.create_file"):
    parent=QFileDialog.getExistingDirectory(self,"Choose allowed parent directory")
    if not parent:return None,""
    target=SafeFileManager([parent]).validate(Path(parent)/action.args["name"])
    if target.exists():raise FileExistsError("Destination already exists; overwrite is disabled")
    label=f"Create {'folder' if tool.endswith('folder') else 'file'}: {target}"
    if tool.endswith('file'):label+=f" ({len(action.args['content'])} characters; exact text shown in separate approval)"
    return {"target":target,"parent":Path(parent)},label
   if tool=="filesystem.search":
    root=QFileDialog.getExistingDirectory(self,"Choose search root (names only)")
    if not root:return None,""
    return {"root":Path(root)},f"Search {action.args['kind']} names under {root} for {action.args['query']!r} (maximum 10,000 entries)"
   if tool=="filesystem.info":
    choice,ok=QInputDialog.getItem(self,"Select metadata target","Choose a file or folder; content is never read.",["File","Folder"],0,False)
    if not ok:return None,""
    selected=QFileDialog.getOpenFileName(self,"Choose file (metadata only)")[0] if choice=="File" else QFileDialog.getExistingDirectory(self,"Choose folder (metadata only)")
    if not selected:return None,""
    target=Path(selected).resolve(); return {"source":target,"root":target.parent if target.is_file() else target},f"Read metadata only: {target}"
   if tool=="filesystem.rename_file":
    source=QFileDialog.getOpenFileName(self,"Select source file (rename)")[0]
    if not source:return None,""
    source=Path(source).resolve(); target=SafeFileManager([source.parent]).validate(source.with_name(action.args["new_name"]))
    if target==source or target.exists():raise FileExistsError("Rename target must be a different, non-existing file")
    return {"source":source,"target":target,"root":source.parent},f"Rename file: {source} → {target}"
   if tool in ("filesystem.copy_file","filesystem.move_file"):
    source=QFileDialog.getOpenFileName(self,"Select source file")[0]
    if not source:return None,""
    source=Path(source).resolve(); destination=QFileDialog.getExistingDirectory(self,"Choose destination directory (must not overwrite)")
    if not destination:return None,""
    target=SafeFileManager([source.parent,destination]).validate(Path(destination)/source.name)
    if target.exists():raise FileExistsError("Destination already exists; overwrite is disabled")
    operation="Copy" if tool.endswith("copy_file") else "Move"
    return {"source":source,"target":target,"root":Path(destination)},f"{operation} file: {source} → {target}"
   if tool=="desktop.screenshot":
    target=data_dir()/"temporary"/("agent-screenshot-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f")+".png")
    return {"target":target},f"Capture screenshot locally: {target}"
   return {},action.describe()
  def plan_failed(self,error,command,provider,engine):
   self.plan_button.setEnabled(True)
   if engine.response_received:
    usage=engine.last_usage
    if usage.get("available"):self.db.record_usage(provider,usage.get("prompt_tokens"),usage.get("completion_tokens"),reported_total=usage.get("total_tokens"))
    else:self.db.record_usage(provider,estimated_tokens=rough_token_estimate(command+engine.last_response_text))
   QMessageBox.warning(self,"Plan unavailable",error)
  def review_plan(self,raw,command,provider,engine):
   self.plan_button.setEnabled(True)
   try:plan=parse_plan(raw)
   except Exception as exc:QMessageBox.warning(self,"Unsafe/invalid plan",str(exc)); return
   usage=engine.last_usage
   if usage.get("available"):self.db.record_usage(provider,usage.get("prompt_tokens"),usage.get("completion_tokens"),reported_total=usage.get("total_tokens"))
   else:self.db.record_usage(provider,estimated_tokens=rough_token_estimate(command+raw))
   self.db.add_message("user",command); self.db.add_message("assistant","Proposed actions: "+plan.summary)
   self.chatlog.append("You (plan request): "+command); self.chatlog.append("Proposed plan: "+plan.summary)
   if not plan.actions:
    QMessageBox.information(self,"No action",plan.summary+"\nNothing was queued or executed."); return
   prepared=[]; targets={}; details=[]
   for index,action in enumerate(plan.actions):
    try:
     target,description=self.prepare_plan_action(action)
    except Exception as exc:
     QMessageBox.warning(self,"Could not prepare action",str(exc)); return
    if target is None:return
    targets[index]=target; details.append(description); prepared.append(action)
   # Window actions are bound to the identity the user just confirmed; unbound actions are refused.
   try:bindings=bind_window_actions(plan,lambda action,index:targets[index].get("window"))
   except Exception as exc:QMessageBox.warning(self,"Window target missing",str(exc)); return
   prompt="Summary: "+plan.summary+"\n\nProposed actions:\n"+"\n".join(f"{i+1}. {item}" for i,item in enumerate(details))+"\n\nApproved window identities are re-checked immediately before execution: a closed, reused, or retitled window cancels the action.\nNothing has run yet. External submission and shell commands are not supported."
   if QMessageBox.question(self,"Review AI task plan",prompt,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
    self.statusBar().showMessage("Plan rejected; no actions were executed.",8000); return
   approvals=set(); permissions=PermissionEngine(self.approve_action,self.db)
   for index,action in enumerate(prepared):
    tool=action.tool; context=targets[index]
    critical={"desktop.screenshot","desktop.window.close","desktop.shortcut","desktop.type_text","filesystem.rename_file","filesystem.move_file"}
    mutating={"desktop.app.launch","desktop.window.focus","filesystem.create_folder","filesystem.create_file","filesystem.copy_file"}
    risk=Risk.CRITICAL if tool in critical else Risk.MUTATING if tool in mutating else Risk.READ_ONLY
    if tool in ("filesystem.create_folder","filesystem.create_file","desktop.screenshot"):target=str(context["target"])
    elif tool=="desktop.app.launch":target=str(context["path"])
    elif tool in WINDOW_TOOLS:
     target=bindings[index].identity.describe()
    elif tool=="desktop.window.list":target="Visible window metadata on this computer"
    elif tool in ("filesystem.rename_file","filesystem.copy_file","filesystem.move_file"):target=f"{context['source']} → {context['target']}"
    elif tool=="filesystem.info":target=str(context["source"])
    elif tool=="filesystem.search":target=str(context["root"])
    else:target=action.args.get("url","")
    action_description=action.describe()
    if tool=="filesystem.create_file":action_description="Create file with exact plain-text content:\n"+action.args["content"]
    if not permissions.authorize(action_description,risk,target):
     self.statusBar().showMessage("Action rejected; queued task cancelled before execution.",8000); return
    approvals.add(index)
   handlers={}
   for index,action in enumerate(prepared):
    if action.tool=="desktop.app.launch":
     name=targets[index]["name"]
     def launch_app(task,name=name):
      task.checkpoint(); process=self.application_launcher.launch(name); return f"Application launched; process id {process.pid}."
     handlers[action.tool+f"#{index}"]=launch_app
    elif action.tool=="desktop.window.list":
     def list_windows(task):
      task.checkpoint(); import os
      windows=[w for w in self.window_manager.list_windows() if w.process_id!=os.getpid()]
      return "Visible windows:\n"+"\n".join(f"{w.title} (PID {w.process_id})" for w in windows[:50])
     handlers[action.tool+f"#{index}"]=list_windows
    elif action.tool in ("desktop.window.focus","desktop.window.close"):
     identity=targets[index]["window"]
     if action.tool.endswith("focus"):
      def focus_window(task,identity=identity):task.checkpoint(); return f"Focused window: {self.window_manager.focus(identity)}"
      handlers[action.tool+f"#{index}"]=focus_window
     else:
      def close_window(task,identity=identity):
       task.checkpoint(); result=self.window_manager.request_close(identity)
       return result.describe()
      handlers[action.tool+f"#{index}"]=close_window
    elif action.tool=="desktop.shortcut":
     identity=targets[index]["window"]; shortcut_name=action.args["name"]
     def send_key(task,identity=identity,shortcut_name=shortcut_name):
      task.checkpoint(); return DesktopAutomation(self.window_manager).shortcut(shortcut_name,identity)
     handlers[action.tool+f"#{index}"]=send_key
    elif action.tool=="desktop.type_text":
     identity=targets[index]["window"]; text=action.args["text"]
     def type_text(task,identity=identity,text=text):
      task.checkpoint(); return DesktopAutomation(self.window_manager).type_text(text,identity,task)
     handlers[action.tool+f"#{index}"]=type_text
    elif action.tool=="browser.navigate":
     url=action.args["url"]
     def navigate(task,url=url):
      task.checkpoint(); self.browser_thread.submit("launch",wait=True); return self.browser_thread.submit("navigate",url,wait=True)
     handlers[action.tool+f"#{index}"]=navigate
    elif action.tool=="browser.read":
     def read(task):
      task.checkpoint(); text=self.browser_thread.submit("read",wait=True); return f"Page text read locally ({len(text)} characters); content was not stored or sent."
     handlers[action.tool+f"#{index}"]=read
    elif action.tool=="desktop.screenshot":
     destination=targets[index]["target"]
     def screenshot(task,destination=destination):
      task.checkpoint(); DesktopAutomation().screenshot(destination)
      if not destination.is_file():raise OSError("Screenshot output was not created")
      return "Screenshot saved locally."
     handlers[action.tool+f"#{index}"]=screenshot
    elif action.tool=="filesystem.create_folder":
     target=targets[index]["target"]
     def create_folder(task,target=target):task.checkpoint(); SafeFileManager([target.parent]).create_folder(target); return f"Folder created: {target}"
     handlers[action.tool+f"#{index}"]=create_folder
    elif action.tool=="filesystem.create_file":
     target=targets[index]["target"]; content=action.args["content"]
     def create_file(task,target=target,content=content):SafeFileManager([target.parent]).create_file(target,content,task); return f"File created: {target}"
     handlers[action.tool+f"#{index}"]=create_file
    elif action.tool=="filesystem.search":
     root=targets[index]["root"]; query=action.args["query"]; kind=action.args["kind"]
     def search_files(task,root=root,query=query,kind=kind):
      result=SafeFileManager([root]).search(root,query,kind,task=task); names=result["matches"][:20]
      return f"Found {len(result['matches'])} match(es), visited {result['visited_entries']} entries; truncated={result['truncated']}.\n"+"\n".join(names)
     handlers[action.tool+f"#{index}"]=search_files
    elif action.tool=="filesystem.info":
     source=targets[index]["source"]; root=targets[index]["root"]
     def file_info(task,source=source,root=root):task.checkpoint(); return str(SafeFileManager([root]).info(source))
     handlers[action.tool+f"#{index}"]=file_info
    elif action.tool=="filesystem.rename_file":
     source=targets[index]["source"]; target=targets[index]["target"]; new_name=action.args["new_name"]
     def rename_file(task,source=source,target=target,new_name=new_name):SafeFileManager([source.parent]).rename_file(source,new_name,task); return f"Renamed to: {target}"
     handlers[action.tool+f"#{index}"]=rename_file
    elif action.tool in ("filesystem.copy_file","filesystem.move_file"):
     source=targets[index]["source"]; target=targets[index]["target"]; roots=[source.parent,target.parent]
     operation=SafeFileManager(roots).copy_file if action.tool.endswith("copy_file") else SafeFileManager(roots).move_file
     def transfer_file(task,operation=operation,source=source,target=target):operation(source,target,task); return f"File operation completed: {target}"
     handlers[action.tool+f"#{index}"]=transfer_file
   dispatch={}
   for index,action in enumerate(prepared):dispatch[(index,action.tool)]=handlers[action.tool+f"#{index}"]
   # Re-verify the live window immediately before each window action runs.
   preconditions=make_window_preconditions(bindings,self.window_manager)
   executor=TaskExecutor(dispatch,preconditions)
   try:
    task_id=self.task_manager.submit(plan.summary,lambda task:executor.execute(plan,task,approvals))
    self.refresh_tasks(); self.statusBar().showMessage("Approved plan queued: "+task_id,8000)
   except Exception as exc:QMessageBox.warning(self,"Could not queue plan",str(exc))
  def chat_reply(self,text,provider_name=None,usage=None,prompt_text=""):
   self._chat_busy=False
   if hasattr(self,"chat_status"):self.chat_status.setText("Reply received from "+(provider_name or "provider")+" and stored locally.")
   self.db.add_message("assistant",text); self.chatlog.append("Assistant: "+text)
   if hasattr(self,"voice_speak_replies") and self.voice_speak_replies.isChecked() and text.strip():
    self.speak_text(text,"Auto-speech: ")
   if provider_name and usage is not None:
    if usage.get("available"):self.db.record_usage(provider_name,usage.get("prompt_tokens"),usage.get("completion_tokens"),reported_total=usage.get("total_tokens"))
    else:self.db.record_usage(provider_name,estimated_tokens=rough_token_estimate(prompt_text+text))
  def handle_chat_failure(self,error,failed_provider,messages,prompt_text):
   self._chat_busy=False
   self.chatlog.append("Error: "+error)
   if hasattr(self,"chat_status"):self.chat_status.setText(f"{failed_provider} request failed: "+error)
   try:
    credentials=CredentialManager(); alternatives=[name for name in CONFIGS if name!=failed_provider and credentials.get(name)]
   except Exception:return
   if not alternatives:return
   choice,ok=QInputDialog.getItem(self,"Provider failover consent",f"{failed_provider} failed. Select an alternative only if you agree to send this conversation to that different provider. No prompt is sent until model selection and confirmation.",alternatives,0,False)
   if ok and choice:self.start_worker(lambda:", ".join(AIEngine(credentials,choice).list_models()),lambda model_text:self.fallback_models_ready(model_text,choice,credentials,messages,prompt_text),lambda e:self.chatlog.append("Alternative provider unavailable: "+e))
  def fallback_models_ready(self,model_text,provider,credentials,messages,prompt_text):
   models=[line for line in model_text.splitlines() if line]
   if not models:QMessageBox.warning(self,"No models","Alternative provider returned no available models."); return
   model,ok=QInputDialog.getItem(self,"Choose fallback model",f"The user-selected provider {provider} will receive the existing conversation after this selection.",models,0,False)
   if not ok or not model:return
   if QMessageBox.question(self,"Confirm data routing",f"Send the existing conversation to {provider} using model {model}? This is a separate provider; its own terms/retention apply and charges may apply under your account. The app cannot guarantee a free tier.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
   engine=AIEngine(credentials,provider,model); self.chatlog.append(f"Retrying once through user-approved provider {provider}…")
   self.start_worker(lambda:engine.chat(messages),lambda reply:self.chat_reply(reply,provider,engine.last_usage,prompt_text),lambda e:self.chatlog.append("Fallback request failed: "+e))
  def clear_chat(self): self.db.clear_history(); self.chatlog.clear()
  def on_task_changed(self,task_id,status):
   if hasattr(self,"task_list"):self.refresh_tasks()
   if status in ("completed","failed","cancelled"):
    item=next((t for t in self.task_manager.snapshot() if t["id"]==task_id),None)
    self.statusBar().showMessage(f"Task {status}: {item['title'] if item else task_id}",10000)
  def tasks(self):
   w,l=self.page("Task Manager"); l.addWidget(_wrapped_label("Local task history. Only application-owned, permission-checked actions may be submitted; AI text is never executed."))
   self.task_list=QListWidget(); self.task_details=QTextEdit(); self.task_details.setReadOnly(True); refresh=QPushButton("Refresh task history"); cancel=QPushButton("Cancel selected running task"); pause=QPushButton("Pause selected task"); resume=QPushButton("Resume selected task"); emergency=QPushButton("EMERGENCY STOP · cancel active tasks and close isolated browser")
   l.addWidget(emergency); l.addWidget(refresh); l.addWidget(self.task_list,1); l.addWidget(QLabel("Selected task result/details (local only)")); l.addWidget(self.task_details); l.addWidget(cancel); l.addWidget(pause); l.addWidget(resume)
   self.task_list.currentItemChanged.connect(self.show_task_details); refresh.clicked.connect(self.refresh_tasks); cancel.clicked.connect(self.cancel_selected_task); pause.clicked.connect(lambda:self.task_action("pause")); resume.clicked.connect(lambda:self.task_action("resume")); emergency.clicked.connect(self.emergency_stop); self.refresh_tasks(); return w
  def emergency_stop(self):
   self._listen_cancel.set(); self._speak_cancel.set(); count=self.task_manager.cancel_all()
   input_note=""
   try:DesktopAutomation().stop(); input_note=" Released held modifiers."
   except Exception:input_note=""
   for worker in list(self._workers):worker.cancel()
   if self.browser_thread.isRunning():self.browser_thread.submit("close")
   self.refresh_tasks(); QMessageBox.information(self,"Emergency stop",f"Cancellation signalled to {count} active task(s), {len(self._workers)} background worker(s), microphone capture, and isolated browser. Cooperative tasks stop at checkpoints; an in-flight synchronous HTTP request or desktop capture may only unwind after its own timeout/return, and an already-sent provider request cannot be recalled.{input_note}")
  def refresh_tasks(self):
   if not hasattr(self,"task_list"):return
   selected=self.task_list.currentItem().data(256) if self.task_list.currentItem() else None
   self.task_list.clear(); selected_row=None
   for item in self.db.tasks():
    row=QListWidgetItem(f"{item['status'].upper()} · {item['title']} · {item['created_at']}")
    row.setData(256,item['id']); self.task_list.addItem(row)
    if item['id']==selected:selected_row=row
   if selected_row:self.task_list.setCurrentItem(selected_row)
   elif self.task_list.count():self.task_list.setCurrentRow(0)
   else:self.task_details.clear()
  def show_task_details(self,current,previous=None):
   if not current:self.task_details.clear(); return
   with self.db.connect() as conn:row=conn.execute("SELECT status,details FROM tasks WHERE id=?",(current.data(256),)).fetchone()
   self.task_details.setPlainText(f"Status: {row['status']}\n\n{row['details'] or ''}" if row else "Task record no longer exists.")
  def task_action(self,operation):
   row=self.task_list.currentItem()
   if not row:return
   try:getattr(self.task_manager,operation)(row.data(256))
   except KeyError:QMessageBox.information(self,"Task","Only tasks from this application session can be controlled.")
   self.refresh_tasks()
  def cancel_selected_task(self):
   row=self.task_list.currentItem()
   if not row:return
   task_id=row.data(256)
   try:self.task_manager.cancel(task_id)
   except KeyError:QMessageBox.information(self,"Task","Only tasks active in this app session can be cancelled.")
   self.refresh_tasks()
  def closeEvent(self,event):
   self._listen_cancel.set(); self._speak_cancel.set(); self.task_manager.shutdown()
   for worker in list(self._workers):worker.cancel()
   for worker in list(self._workers):
    if not worker.wait(50000):
     self.statusBar().showMessage("A background operation is still unwinding; close again after it exits."); event.ignore(); return
   if self.browser_thread.isRunning():
    self.browser_thread.stop_requested.set(); self.browser_thread.commands.put(("shutdown","",None,None))
    if not self.browser_thread.wait(20000):
     self.statusBar().showMessage("Browser is still shutting down; close again after it exits."); event.ignore(); return
   # Only reached when the window really is closing (the ignore() paths
   # above return first), so the size/position saved here is the user's
   # actual last window, maximised/snapped state included.
   self._save_window_geometry()
   event.accept()
  def permissions(self):
   w,l=self.page("Permission Center"); l.addWidget(_wrapped_label("Every approved action is specific to that action and target. No blanket grants.")); self.permission_log=QListWidget(); refresh=QPushButton("Refresh local permission log"); l.addWidget(refresh); l.addWidget(self.permission_log); refresh.clicked.connect(self.refresh_permissions); self.refresh_permissions(); return w
  def approve_action(self,action,target,risk):
   detail=f"Action: {action}\nTarget: {target}\nRisk level: {risk.name}\n\nThis approval applies only to this single operation."
   box=QMessageBox(self); box.setWindowTitle("Approval required"); box.setTextFormat(Qt.TextFormat.PlainText); box.setText(detail)
   box.setStandardButtons(QMessageBox.Yes|QMessageBox.No); box.setDefaultButton(QMessageBox.No)
   return box.exec()==QMessageBox.Yes
  def refresh_permissions(self):
   self.permission_log.clear()
   with self.db.connect() as conn: rows=conn.execute("SELECT action,decision,created_at FROM permission_logs ORDER BY id DESC LIMIT 100").fetchall()
   for row in rows:self.permission_log.addItem(f"{row['created_at']} · {row['decision'].upper()} · {row['action']}")
  def voice(self):
   w,l=self.page("Offline Voice Assistant"); l.addWidget(_wrapped_label("Microphone is never opened in the background. Press Listen to capture a short clip locally; audio/transcript are not sent to an API. Recognition language and quality depend on your chosen English/Bengali Vosk model.")); self.voice_status=_wrapped_label("Idle · no microphone active"); l.addWidget(self.voice_status)
   self.mic_choice=QComboBox(); self.mic_choice.addItem("Default system microphone",None); refresh_mics=QPushButton("Refresh microphone devices"); model=QPushButton("Choose offline Vosk model folder…"); self.voice_model_status=QLabel("No model selected (default app data location will be checked)."); self.restore_voice_preferences()
   self.voice_mode=QComboBox(); self.voice_mode.addItem("After recognition: fill the chat box only","fill"); self.voice_mode.addItem("After recognition: send as chat message","send"); self.voice_mode.addItem("After recognition: prepare local action plan (still needs review)","plan")
   self.voice_speak_replies=QCheckBox("Speak AI replies automatically with local system TTS")
   l.addWidget(_wrapped_label("Spoken-command follow-up (chat send/plan sends text to the selected AI provider; plan actions still need per-action approval)")); l.addWidget(self.voice_mode); l.addWidget(self.voice_speak_replies)
   listen=QPushButton("Start listening (up to 7 seconds)"); stop=QPushButton("Stop listening"); speak=QPushButton("Speak selected chat response"); stop_speech=QPushButton("Stop speaking")
   l.addWidget(self.mic_choice); l.addWidget(refresh_mics); l.addWidget(model); l.addWidget(self.voice_model_status); l.addWidget(listen); l.addWidget(stop); l.addWidget(speak); l.addWidget(stop_speech)
   self.mic_choice.currentIndexChanged.connect(self.save_microphone_choice); listen.clicked.connect(self.start_listening); stop.clicked.connect(self.stop_listening); speak.clicked.connect(self.speak_selected); stop_speech.clicked.connect(self.stop_speaking); refresh_mics.clicked.connect(self.refresh_microphones); model.clicked.connect(self.choose_voice_model); return w
  def refresh_microphones(self):
   self.mic_choice.clear(); self.mic_choice.addItem("Default system microphone",None)
   try:
    for device_id,name in self.voice_engine.input_devices():self.mic_choice.addItem(f"{name} (device {device_id})",device_id)
    saved=getattr(self,"_pending_voice_device",None)
    if saved is not None:
     index=self.mic_choice.findData(saved)
     if index>=0:self.mic_choice.setCurrentIndex(index)
    self.voice_status.setText(f"Found {self.mic_choice.count()-1} input device(s); microphone remains inactive until Listen.")
   except Exception as exc:self.voice_status.setText(str(exc))
  def save_microphone_choice(self,index):
   device=self.mic_choice.itemData(index)
   self.db.set_setting("voice_input_device","" if device is None else str(device))
  def restore_voice_preferences(self):
   """Reapply the saved Vosk model path and microphone choice from local settings only."""
   from pathlib import Path
   saved_model=self.db.setting("voice_model_path","")
   if saved_model and Path(saved_model).is_dir():
    self.voice_engine=OfflineVoice(Path(saved_model))
    self.voice_model_status.setText("Saved offline model: "+saved_model)
   saved_device=self.db.setting("voice_input_device","")
   if saved_device:
    try:self._pending_voice_device=int(saved_device)
    except ValueError:self._pending_voice_device=None
  def choose_voice_model(self):
   path=QFileDialog.getExistingDirectory(self,"Choose local Vosk model directory")
   if not path:return
   from pathlib import Path
   model_path=Path(path)
   if not model_path.is_dir():QMessageBox.warning(self,"Invalid model folder","Choose a directory containing a Vosk model."); return
   self.voice_engine=OfflineVoice(model_path); self.voice_model_status.setText("Offline model path: "+path)
   self.db.set_setting("voice_model_path",str(model_path))
  def start_listening(self):
   self._listen_cancel.clear(); self.voice_status.setText("Listening locally… audio is not uploaded.")
   device=self.mic_choice.currentData()
   self.start_worker(lambda:self.voice_engine.listen(7,self._listen_cancel,device),self.voice_result,lambda e:self.voice_status.setText("Voice unavailable/error: "+e))
  def voice_result(self,text):
   self.voice_status.setText("Recognized locally: "+(text or "(no speech recognized)"))
   if not text or not hasattr(self,"chat_input"):return
   self.chat_input.setText(text)
   mode=self.voice_mode.currentData() if hasattr(self,"voice_mode") else "fill"
   if mode=="send":self.send_chat()
   elif mode=="plan":
    try:self.plan_command()
    except Exception as exc:self.voice_status.setText("Could not prepare a plan from the transcript: "+str(exc))
  def stop_listening(self):
   self._listen_cancel.set(); self.voice_status.setText("Stopping microphone capture…")
  def speak_text(self,text,prefix=""):
   self._speak_cancel.clear(); spoken=text
   self.start_worker(lambda:self.voice_engine.speak(spoken,cancel_event=self._speak_cancel),lambda result:self.voice_status.setText(prefix+result),lambda e:self.voice_status.setText(prefix+"unavailable: "+e))
  def speak_selected(self):
   text=self.chatlog.textCursor().selectedText() if hasattr(self,"chatlog") else ""
   if not text:QMessageBox.information(self,"Text to speech","Select text in AI Chat first."); return
   self._speak_cancel.clear(); self.voice_status.setText("Speaking with local system speech engine…")
   self.start_worker(lambda:self.voice_engine.speak(text,cancel_event=self._speak_cancel),lambda result:self.voice_status.setText(result),lambda e:self.voice_status.setText("Speech error: "+e))
  def stop_speaking(self):
   self._speak_cancel.set(); self.voice_status.setText("Stopping speech at the next sentence/chunk boundary…")
  def desktop(self):
   w,l=self.page("Desktop Control"); l.addWidget(_wrapped_label("Windows operations are restricted to user-selected allowlisted apps/windows. Input and close actions need per-action approval; no shell execution."))
   detect=QPushButton("Detect installed apps"); add=QPushButton("Add executable to launch allowlist…"); remove=QPushButton("Remove selected allowlisted app"); launch=QPushButton("Launch selected allowlisted app (approval)"); self.allowed_app_list=QListWidget(); self.detected_app_list=QListWidget(); self.desktop_status=_wrapped_label("Windows-only controls require Windows and optional pywin32/PyAutoGUI.")
   l.addWidget(detect); l.addWidget(self.detected_app_list); l.addWidget(add); l.addWidget(remove); l.addWidget(self.allowed_app_list); l.addWidget(launch)
   detect.clicked.connect(self.detect_apps); add.clicked.connect(self.add_allowed_app); remove.clicked.connect(self.remove_allowed_app); launch.clicked.connect(self.launch_allowed_app); self.refresh_allowed_apps()
   self.windows_list=QListWidget(); refresh_windows=QPushButton("Refresh visible windows"); focus=QPushButton("Focus selected window (approval)"); close=QPushButton("Request close selected window (approval)"); shortcut=QPushButton("Send safe keyboard shortcut (approval)"); type_button=QPushButton("Type approved text into active window…"); click=QPushButton("Click at current pointer location (approval)"); move=QPushButton("Move pointer to entered coordinates (approval)")
   l.addWidget(QLabel("Windows")); l.addWidget(refresh_windows); l.addWidget(self.windows_list); l.addWidget(focus); l.addWidget(close); l.addWidget(shortcut); l.addWidget(type_button); l.addWidget(click); l.addWidget(move)
   refresh_windows.clicked.connect(self.refresh_windows); focus.clicked.connect(lambda:self.window_action("focus")); close.clicked.connect(lambda:self.window_action("close")); shortcut.clicked.connect(self.send_shortcut); type_button.clicked.connect(self.type_approved_text); click.clicked.connect(self.click_current_pointer); move.clicked.connect(self.move_pointer)
   folder=QPushButton("Create folder (approval required)"); capture=QPushButton("Capture desktop screenshot locally"); self.screenshot_status=_wrapped_label(""); self.screenshot_preview=QLabel("No screenshot captured"); self.screenshot_preview.setMinimumHeight(100); self.screenshot_preview.setMaximumHeight(300); self.screenshot_preview.setScaledContents(True)
   l.addWidget(folder); l.addWidget(capture); l.addWidget(self.screenshot_status); l.addWidget(self.screenshot_preview,1); folder.clicked.connect(self.create_folder); capture.clicked.connect(self.capture_screenshot); return w
  def persist_app_allowlist(self):
   self.db.set_setting("allowed_apps",json.dumps({name:str(path) for name,path in self.application_launcher.list_allowed().items()}))
   self.refresh_allowed_apps()
  def refresh_allowed_apps(self):
   if not hasattr(self,"allowed_app_list"):return
   self.allowed_app_list.clear()
   for name,path in self.application_launcher.list_allowed().items():
    item=QListWidgetItem(f"{name} — {path}"); item.setData(256,name); self.allowed_app_list.addItem(item)
  def detect_apps(self):
   self.desktop_status.setText("Scanning Windows installed-app metadata and Start Menu shortcuts…")
   self.start_worker(lambda:json.dumps([{"name":app.name,"path":str(app.executable)} for app in self.application_launcher.detect_installed()],ensure_ascii=False),self.show_detected_apps,lambda e:self.desktop_status.setText("App detection unavailable: "+e))
  def show_detected_apps(self,text):
   self.detected_app_list.clear()
   for app in json.loads(text):
    name,path=app["name"],app["path"]; item=QListWidgetItem(f"{name} — {path}"); item.setData(256,(name,path)); self.detected_app_list.addItem(item)
   self.desktop_status.setText(f"Detected {self.detected_app_list.count()} executable entries; discovery does not grant launch permission.")
  def add_allowed_app(self):
   path,_=QFileDialog.getOpenFileName(self,"Select a specific executable to allow", "", "Applications (*.exe)")
   if not path:return
   from pathlib import Path
   default=Path(path).stem; alias,ok=QInputDialog.getText(self,"Allow app launch","Short allowlist name:",text=default)
   if not ok or not alias.strip():return
   if QMessageBox.question(self,"Confirm app allowlist",f"Allow ROHAN DESKTOP AI to launch this executable only, without command arguments?\n{path}",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
   try:self.application_launcher.allow(alias.strip(),path); self.persist_app_allowlist(); self.desktop_status.setText("Application added to local allowlist.")
   except Exception as exc:QMessageBox.warning(self,"Could not allow app",str(exc))
  def remove_allowed_app(self):
   item=self.allowed_app_list.currentItem()
   if not item:return
   name=item.data(256)
   if QMessageBox.question(self,"Remove allowlist entry",f"Remove {name} from the local launch allowlist?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
    self.application_launcher.remove(name); self.persist_app_allowlist()
  def launch_allowed_app(self):
   names=list(self.application_launcher.list_allowed())
   if not names:QMessageBox.information(self,"No allowed apps","Add a specific executable first."); return
   name,ok=QInputDialog.getItem(self,"Launch allowlisted app","Choose exact allowlist entry:",names,0,False)
   if ok:self.queue_app_launch(name)
  def queue_app_launch(self,name):
   path=self.application_launcher.list_allowed().get(name)
   if not path:return
   permission=PermissionEngine(self.approve_action,self.db)
   if not permission.authorize("Launch allowlisted application",Risk.MUTATING,str(path)):return
   self.task_manager.submit("Launch app: "+name,lambda task:(task.checkpoint(),self.application_launcher.launch(name).pid)[1])
  def refresh_windows(self):
   self.windows_list.clear()
   try:
    import os
    for window in self.window_manager.list_windows():
     if window.process_id==os.getpid():continue
     row=QListWidgetItem(f"{window.title} · PID {window.process_id}"); row.setData(256,(window.handle,window.title,window.process_id)); self.windows_list.addItem(row)
    self.desktop_status.setText(f"Listed {self.windows_list.count()} visible top-level windows; titles stay local.")
   except Exception as exc:self.desktop_status.setText("Window enumeration unavailable: "+str(exc))
  def prepare_desktop_targets(self):
   self.refresh_windows()
   self.pages.setCurrentIndex(next(i for i in range(self.nav.count()) if self.nav.item(i).text()=="Desktop Control"))
   QMessageBox.information(self,"Select a target window","The proposed plan acts only on a window you select. Click Refresh visible windows, highlight the exact window, then retry the plan action."); return None,""
  def selected_window_safe(self):
   if not (hasattr(self,"windows_list") and self.windows_list.currentItem()):
    raise RuntimeError("Open Desktop Control, refresh visible windows, and select the exact target window before approving a window action")
   return self.require_selected_window()
  def require_selected_window(self):
   """Return the user-selected window, re-reading the live list; never auto-pick one."""
   row=self.windows_list.currentItem() if hasattr(self,"windows_list") else None
   if not row:raise RuntimeError("Select a target window on the Desktop Control page first")
   handle,title,pid=row.data(256)
   current=next((w for w in self.window_manager.list_windows() if w.handle==handle and w.process_id==pid and w.title==title),None)
   if not current:raise RuntimeError("The selected window is gone or changed; refresh the window list and select it again")
   return current
  def window_action(self,operation):
   try:identity=self.selected_window_safe().identity()
   except Exception as exc:self.desktop_status.setText(str(exc)); return
   risk=Risk.CRITICAL if operation=="close" else Risk.MUTATING
   label="Request graceful window close" if operation=="close" else "Focus window"
   if not PermissionEngine(self.approve_action,self.db).authorize(label,risk,identity.describe()):return
   def execute(task,identity=identity):
    task.checkpoint(); self.window_manager.verify(identity)
    if operation=="close":return self.window_manager.request_close(identity).describe()
    return f"Focused window: {self.window_manager.focus(identity)}"
   self.task_manager.submit(f"{label}: {identity.title}",execute)
  def send_shortcut(self):
   name,ok=QInputDialog.getItem(self,"Safe keyboard shortcut","Select one built-in shortcut:",list(SHORTCUTS),0,False)
   if not ok:return
   try:identity=self.selected_window_safe().identity()
   except Exception as exc:self.desktop_status.setText(str(exc)); return
   if not PermissionEngine(self.approve_action,self.db).authorize("Send keyboard shortcut: "+name,Risk.CRITICAL,identity.describe()):return
   def execute(task,identity=identity,name=name):
    task.checkpoint(); return DesktopAutomation(self.window_manager).shortcut(name,identity)
   self.task_manager.submit("Shortcut "+name,execute)
  def type_approved_text(self):
   text,ok=QInputDialog.getMultiLineText(self,"Text to type","Text will be sent only after approval; maximum 500 characters:")
   if not ok or not text:return
   if len(text)>500:QMessageBox.warning(self,"Text too long","Typing is limited to 500 characters."); return
   try:identity=self.selected_window_safe().identity()
   except Exception as exc:self.desktop_status.setText(str(exc)); return
   if not PermissionEngine(self.approve_action,self.db).authorize("Type exact text:\n"+text,Risk.CRITICAL,identity.describe()):return
   def execute(task,identity=identity,text=text):
    task.checkpoint(); return DesktopAutomation(self.window_manager).type_text(text,identity,task)
   self.task_manager.submit("Type text in "+identity.title,execute)
  def click_current_pointer(self):
   try:
    automation=DesktopAutomation(self.window_manager); x,y=automation.pointer_position(); identity=self.selected_window_safe().identity()
   except Exception as exc:self.desktop_status.setText("Mouse input unavailable: "+str(exc)); return
   if not PermissionEngine(self.approve_action,self.db).authorize("Click at exact screen point",Risk.CRITICAL,f"({x},{y}) with {identity.describe()} foreground"):return
   def execute(task,identity=identity,x=x,y=y):
    task.checkpoint(); return automation.click(x,y,identity)
   self.task_manager.submit(f"Mouse click ({x},{y})",execute)
  def move_pointer(self):
   try:automation=DesktopAutomation(); width,height=automation.screen_size()
   except Exception as exc:self.desktop_status.setText("Mouse control unavailable: "+str(exc)); return
   x,ok=QInputDialog.getInt(self,"Move pointer","Screen X coordinate:",0,0,width-1)
   if not ok:return
   y,ok=QInputDialog.getInt(self,"Move pointer","Screen Y coordinate:",0,0,height-1)
   if not ok:return
   if not PermissionEngine(self.approve_action,self.db).authorize("Move pointer",Risk.MUTATING,f"Screen ({x},{y})"):return
   self.task_manager.submit("Move mouse pointer",lambda task:(task.checkpoint(),DesktopAutomation().move_mouse(x,y))[1])
  def capture_screenshot(self):
   if QMessageBox.question(self,"Capture screenshot","Capture the current desktop and save it locally? This image can contain private information and will not be uploaded automatically.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
   destination=data_dir()/"temporary"/("screenshot-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f")+".png")
   self.screenshot_status.setText("Capturing locally…")
   self.start_worker(lambda:DesktopAutomation().screenshot(destination),self.show_screenshot,lambda e:self.screenshot_status.setText("Screenshot unavailable: "+e))
  def show_screenshot(self,path):
   pixmap=QPixmap(path)
   if pixmap.isNull():self.screenshot_status.setText("Screenshot saved locally; preview could not be loaded."); return
   self.screenshot_preview.setPixmap(pixmap); self.screenshot_status.setText("Saved only on this computer: "+path)
  def create_folder(self):
   parent=QFileDialog.getExistingDirectory(self,"Choose allowed parent directory")
   if not parent:return
   name,ok=QInputDialog.getText(self,"New folder","Folder name:")
   if not ok or not name.strip():return
   from pathlib import Path
   target=Path(parent)/name.strip()
   try:
    manager=SafeFileManager([parent]); target=manager.validate(target)
    permission=PermissionEngine(self.approve_action,self.db)
    if not permission.authorize("Create new folder",Risk.MUTATING,str(target)):
     QMessageBox.information(self,"Rejected","No changes were made."); return
    manager.create_folder(target)
    QMessageBox.information(self,"Created",f"Folder created:\n{target}")
   except Exception as exc:QMessageBox.warning(self,"Could not create folder",str(exc))
  def browser(self):
   w,l=self.page("Isolated Browser"); l.addWidget(_wrapped_label("Launch is explicit and uses an application-owned profile, not your default Chrome profile. Page text stays local unless you manually paste it into AI chat. Websites are untrusted; sign-in and security challenges remain manual."))
   self.browser_url=QLineEdit(); self.browser_url.setPlaceholderText("https://example.com"); self.browser_status=_wrapped_label("Browser not launched"); self.browser_text=QTextEdit(); self.browser_text.setReadOnly(True)
   launch=QPushButton("Launch isolated browser"); navigate=QPushButton("Open URL"); read=QPushButton("Read page text locally")
   l.addWidget(launch); l.addWidget(self.browser_url); l.addWidget(navigate); l.addWidget(read); l.addWidget(self.browser_status); l.addWidget(self.browser_text,1)
   self.browser_thread.status.connect(self.browser_update); self.browser_thread.failed.connect(self.browser_error)
   launch.clicked.connect(lambda:self.browser_thread.submit("launch")); navigate.clicked.connect(self.navigate_browser); read.clicked.connect(lambda:self.browser_thread.submit("read")); return w
  def navigate_browser(self):
   url=self.browser_url.text().strip()
   if not url:return
   from urllib.parse import urlparse
   if urlparse(url).scheme not in ("http","https") or not urlparse(url).hostname:
    QMessageBox.warning(self,"Invalid URL","Enter an absolute HTTP or HTTPS address."); return
   self.browser_thread.submit("navigate",url)
  def browser_update(self,text):
   if text.startswith("PAGE_TEXT:"):self.browser_text.setPlainText(text[len("PAGE_TEXT:"):][:12000])
   else:self.browser_status.setText(text)
  def browser_error(self,text):self.browser_status.setText(text)
  def update_center(self):
   w,l=self.page("Update Center")
   l.addWidget(QLabel(f"Installed version {app_version.APP_VERSION} · {running_mode()} mode"))
   l.addWidget(_wrapped_label("Updates come from the project's public GitHub Releases using the GitHub REST API. No browser is opened, and no GitHub account is needed."))
   self.update_status=QLabel("No update check has run in this session.")
   self.update_status.setWordWrap(True); l.addWidget(self.update_status)
   self.update_notes=QTextEdit(); self.update_notes.setReadOnly(True); self.update_notes.setPlaceholderText("Release notes appear here after a check."); l.addWidget(self.update_notes,1)
   self.update_stages=QListWidget(); l.addWidget(self.update_stages)
   self.update_progress=QLabel(""); l.addWidget(self.update_progress)
   check=QPushButton("Check for updates"); install=QPushButton("Update now"); cancel=QPushButton("Cancel")
   unsigned=QCheckBox("Allow updates without a signature (only if this build has no key)")
   unsigned.setChecked(self.db.setting("allow_unsigned_updates","0")=="1")
   for control in (check,install,cancel,unsigned):l.addWidget(control)
   check.clicked.connect(lambda:self.start_update_check(force=False))
   install.clicked.connect(self.install_update)
   cancel.clicked.connect(self.cancel_update)
   unsigned.toggled.connect(lambda on:self.db.set_setting("allow_unsigned_updates","1" if on else "0"))
   self.update_install_button=install; install.setEnabled(False)
   cached=self._update_engine_instance().client.cached_result()
   if cached is not None:
    self.show_update_result(cached, from_cache=True)
   return w
  def _update_engine_instance(self):
   if self._update_engine is None:
    self._update_engine=UpdateEngine(
     data_dir(),
     allow_unsigned=self.db.setting("allow_unsigned_updates","0")=="1",
     report=self.update_stage_event)
   return self._update_engine
  def start_update_check(self, force=False, automatic=False):
   engine=self._update_engine_instance()
   engine.allow_unsigned=self.db.setting("allow_unsigned_updates","0")=="1"
   if hasattr(self,"update_status"):self.update_status.setText("Checking GitHub Releases…")
   if not automatic and self.nav.currentItem() and self.nav.currentItem().text()!="Update Center":
    self.pages.setCurrentIndex(next(i for i in range(self.nav.count()) if self.nav.item(i).text()=="Update Center"))
   self.start_worker(
    lambda:engine.check(force=force),
    lambda result:self.update_check_completed(result, automatic),
    lambda e:self.update_failed(str(e)))
  def check_updates_on_startup(self):
   """Check quietly after the main window is visible; never install without consent."""
   self.start_update_check(automatic=True)
  def update_check_completed(self,result,automatic=False):
   self.show_update_result(result)
   if automatic and result.has_update:
    answer=QMessageBox.question(
     self,"Update available",
     f"ROHAN DESKTOP AI {result.latest.version} is available "
     f"(installed: {result.current_version}). Open the Update Center to review it?",
     QMessageBox.Yes|QMessageBox.No,QMessageBox.Yes)
    if answer==QMessageBox.Yes:
     for index in range(self.nav.count()):
      if self.nav.item(index).text()=="Update Center":
       self.nav.setCurrentRow(index)
       break
  def update_stage_event(self,stage):
   # Called from a worker thread; the signal hop keeps Qt single-threaded.
   try:self.task_events.changed.emit("update:"+stage.icon()+" "+stage.name, stage.detail[:300])
   except Exception:pass
  def show_update_result(self,result,from_cache=False):
   if not hasattr(self,"update_status"):return
   label={"update":"Update available","current":"Up to date","offline":"Offline","rate_limited":"Rate limited","no_release":"No release published","error":"Check failed"}.get(result.status,result.status)
   suffix=" (saved result)" if (from_cache or result.from_cache) else ""
   self.update_status.setText(f"{label}{suffix} — {result.summary()}")
   if result.latest is not None:
    self.update_notes.setPlainText(result.latest.notes[:20000] or "(No release notes in this release.)")
   self._last_update_result=result
   if hasattr(self,"update_install_button"):self.update_install_button.setEnabled(result.has_update)
  def update_failed(self,message):
   if hasattr(self,"update_status"):self.update_status.setText("Update check failed: "+message+". The application keeps working normally.")
  def install_update(self):
   result=getattr(self,"_last_update_result",None)
   if result is None or not result.has_update:
    QMessageBox.information(self,"No update","Check for updates first; no newer release is available."); return
   release=result.latest
   backups="A verified backup of your local database and settings is taken first."
   message=(f"Install version {release.version}?" + chr(10) + chr(10) + backups + chr(10) +
    "Your conversations, API keys, settings, browser profile, and voice preferences are preserved. "
    "Unsigned updates are refused unless you enabled them on this page.")
   if QMessageBox.question(self,"Install update",message,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
   engine=self._update_engine_instance()
   engine.allow_unsigned=self.db.setting("allow_unsigned_updates","0")=="1"
   engine.cancel=self._update_cancel.is_set
   self._update_cancel.clear(); self.update_stages.clear(); self.update_progress.setText("Starting…")
   self.update_install_button.setEnabled(False)
   self.start_worker(lambda:engine.install(release),self.update_installed,self.update_failed)
  def update_installed(self,outcome):
   for stage in outcome.stages:
    self.update_stages.addItem(stage.icon()+" "+stage.name+": "+stage.detail)
   self.update_status.setText(outcome.message)
   if outcome.ok:
    self.update_progress.setText("Restart the application to use the new version.")
   else:
    self.update_progress.setText("The update was not applied. Your data is unchanged.")
   self.update_install_button.setEnabled(False)
  def cancel_update(self):
   self._update_cancel.set(); self.update_progress.setText("Cancelling after the current step…")
  def settings(self):
   w,l=self.page("Local Settings & Data"); l.addWidget(_wrapped_label("Application data is stored locally under the OS user-data directory. No cloud backup."))
   self.language_choice=QComboBox(); self.language_choice.addItems(["English","বাংলা"]); self.language_choice.setCurrentText(self.db.setting("language","English")); l.addWidget(_wrapped_label("Preferred language (saved; full UI translation is not yet available)")); l.addWidget(self.language_choice)
   save=QPushButton("Save language preference"); clear=QPushButton("Clear conversation history"); clear_tasks=QPushButton("Clear task history"); backup=QPushButton("Create local database backup…"); restore=QPushButton("Restore database backup…"); self.settings_status=_wrapped_label("")
   for control in (save,clear,clear_tasks,backup,restore,self.settings_status):l.addWidget(control)
   save.clicked.connect(lambda:self.db.set_setting("language",self.language_choice.currentText()))
   clear.clicked.connect(self.confirm_clear_history); clear_tasks.clicked.connect(self.confirm_clear_tasks); backup.clicked.connect(self.create_backup); restore.clicked.connect(self.restore_backup)
   return w
  def confirm_clear_history(self):
   if QMessageBox.question(self,"Clear history","Permanently clear locally stored conversation history? Pending chat responses will be discarded in the UI.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
    for worker in list(self._workers):worker.cancel()
    self.db.clear_history(); self.chatlog.clear() if hasattr(self,"chatlog") else None; self.settings_status.setText("Conversation history cleared; canceled worker results will not be saved.")
  def confirm_clear_tasks(self):
   if any(t['status'] in ("pending","running","paused") for t in self.task_manager.snapshot()):
    QMessageBox.warning(self,"Tasks still active","Cancel or wait for all active tasks before clearing task history."); return
   if QMessageBox.question(self,"Clear task history","Clear all saved task records? This cannot be undone.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
    self.db.clear_tasks(); self.refresh_tasks(); self.settings_status.setText("Task history cleared.")
  def create_backup(self):
   path,_=QFileDialog.getSaveFileName(self,"Create local backup","rohan-ai-backup.db","SQLite database (*.db)")
   if path:
    try:self.db.backup(path); self.settings_status.setText("Local backup created: "+path)
    except Exception as exc:QMessageBox.warning(self,"Backup failed",str(exc))
  def restore_backup(self):
   path,_=QFileDialog.getOpenFileName(self,"Select local backup","","SQLite database (*.db)")
   if not path:return
   active=any(t['status'] in ("pending","running","paused") for t in self.task_manager.snapshot())
   if active or self._workers:
    QMessageBox.warning(self,"App is busy","Wait for or cancel active tasks and background requests before restoring a database."); return
   if QMessageBox.question(self,"Restore backup","Replace current local data from this backup? A pre-restore backup will be saved first.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
   try:
    self.db.restore(path); self.settings_status.setText("Backup restored. Reopen app if pages show stale data.")
    if hasattr(self,"chatlog"):
     self.chatlog.clear()
     for msg in self.db.messages():self.chatlog.append(msg["role"].title()+": "+msg["content"])
    self.refresh_tasks(); self.refresh_permissions()
   except Exception as exc:QMessageBox.warning(self,"Restore failed",str(exc))

def launch():
 if QMainWindow is None:
  print(f"PySide6 could not load ({_QT_IMPORT_ERROR}). Install dependencies with: python -m pip install -r requirements.txt; on Linux, install the system Qt/OpenGL runtime libraries.")
  return 2
 app=QApplication(sys.argv)
 from app.utils.logging_setup import configure_logging
 configure_logging(); window=MainWindow(); window.show()
 # Delay network I/O until the UI is visible. The check is throttled/cached by the updater;
 # applying any available update still requires the user's explicit action in Update Center.
 QTimer.singleShot(2500, window.check_updates_on_startup)
 return app.exec()
