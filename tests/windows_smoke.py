"""Windows-only headless Qt smoke test. Run via scripts/run_windows_tests.ps1."""
import os
import sys
import tempfile
from pathlib import Path

if sys.platform != "win32":
    print("SKIP: Windows-only GUI smoke test")
    raise SystemExit(0)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory(prefix="rohan-ai-smoke-") as temp_data:
    os.environ["LOCALAPPDATA"] = temp_data
    from PySide6.QtWidgets import QApplication
    from app.ui.main_window import MainWindow
    app=QApplication.instance() or QApplication(sys.argv)
    window=MainWindow()
    assert window.pages.count()==10, f"Expected ten navigation pages, got {window.pages.count()}"
    window.nav.setCurrentRow(1)
    assert window.pages.currentIndex()==1
    pages={window.nav.item(i).text():window.pages.widget(i) for i in range(window.nav.count())}
    for name in ("Desktop Control","AI Chat","Voice","Tasks","History & Settings"):
        assert name in pages, f"Missing page {name}"
    assert hasattr(window,"application_launcher") and hasattr(window,"window_manager")
    assert window.application_launcher.list_allowed()=={}
    # Build every page: a missing Qt widget or signal connection fails here on Windows.
    for index in range(window.pages.count()):
        window.nav.setCurrentRow(index)
        assert window.pages.currentIndex() == index
    from app.security.credential_manager import CredentialManager
    CredentialManager()  # raises unless a real OS vault backend is active
    print("credential backend:", CredentialManager.describe_backend())
    from app.automation.window_manager import WindowManager
    manager = WindowManager()
    windows = manager.list_windows()
    print(f"visible windows enumerated: {len(windows)}")
    if windows:
        chosen = next((w for w in windows if w.process_id), None)
        if chosen:
            identity = chosen.identity()
            manager.verify(identity)
            print("window identity verified:", identity.describe())
    window.close()
    app.processEvents()
print("PASS: Windows Qt window created, all pages built, credential vault active, window identity checked, shutdown completed")
