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
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication
    from app.ui.main_window import MainWindow
    app=QApplication.instance() or QApplication(sys.argv)
    window=MainWindow()
    assert window.pages.count()==11, f"Expected eleven navigation pages, got {window.pages.count()}"
    # Startup geometry: small enough to snap to half the screen, and placed
    # so its centre (and therefore its title bar) is on a connected screen.
    assert window.minimumSize().width()==640 and window.minimumSize().height()==480, (
        f"Expected a 640x480 minimum window size, got {window.minimumSize().width()}x{window.minimumSize().height()}")
    screens=app.screens() or [app.primaryScreen()]
    frame=window.frameGeometry()
    assert any(screen.availableGeometry().contains(frame.center()) for screen in screens), (
        f"Window centre {frame.center()} is off-screen: {frame}")
    assert any(screen.availableGeometry().intersects(frame) for screen in screens), (
        f"Window {frame} does not intersect any screen")
    window.nav.setCurrentRow(1)
    assert window.pages.currentIndex()==1
    # The list items show translated labels; the page names live in the item data.
    pages={window.nav.item(i).data(Qt.ItemDataRole.UserRole):window.pages.widget(i) for i in range(window.nav.count())}
    for name in ("Desktop Control","AI Chat","Voice","Tasks","History & Settings"):
        assert name in pages, f"Missing page {name}"
    # Chat-first shell: the app opens on the chat screen; Settings swaps the sidebar for the settings list.
    window.nav.setCurrentRow(window.nav_row("AI Chat"))
    assert not window.settings_open() and window.sidebar.list is not None
    window.open_settings("Desktop Control")
    assert window.settings_open() and window.pages.currentIndex()==window.nav_row("Desktop Control")
    window.close_settings()
    assert not window.settings_open() and window.pages.currentIndex()==window.nav_row("AI Chat")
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
    # Closing must persist the window geometry for the next launch (the
    # value is validated against the connected screens on restore).
    saved_geometry=QSettings("RohanMakesBD", "ROHAN DESKTOP AI").value("mainWindowGeometry")
    assert saved_geometry, "Window geometry was not saved on close"
print("PASS: Windows Qt window created, all pages built, credential vault active, window identity checked, shutdown completed")
