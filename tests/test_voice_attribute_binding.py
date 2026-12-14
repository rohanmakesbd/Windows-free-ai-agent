"""The voice engine and the voice page builder must not share one attribute name.

`("Voice", self.voice)` in the page list resolves an attribute. If the engine were stored as
`self.voice`, it would shadow `def voice(self)` and the page list would hold a non-callable
object, raising TypeError while building the window. This regression test pins the contract.
"""
import ast
from pathlib import Path

import pytest

MAIN_WINDOW = Path(__file__).resolve().parents[1] / "app" / "ui" / "main_window.py"


@pytest.fixture(scope="module")
def tree():
    return ast.parse(MAIN_WINDOW.read_text(encoding="utf-8"))


def test_engine_is_stored_under_voice_engine(tree):
    """Every OfflineVoice construction must assign to self.voice_engine."""
    assignments = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (isinstance(target, ast.Attribute)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "self"
                        and isinstance(node.value, ast.Call)
                        and getattr(node.value.func, "id", "") == "OfflineVoice"):
                    assignments.append(target.attr)
    assert assignments, "no OfflineVoice construction found; the test would be vacuous"
    assert set(assignments) == {"voice_engine"}, \
        f"OfflineVoice assigned to unexpected attributes: {set(assignments)}"


def test_no_self_voice_assignment_remains(tree):
    """`self.voice = ...` must never appear: it would shadow the page builder method."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if (isinstance(target, ast.Attribute)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "self"
                        and target.attr == "voice"):
                    raise AssertionError(
                        "self.voice is assigned somewhere; it must be self.voice_engine")


def test_engine_method_calls_use_voice_engine(tree):
    """listen/speak/input_devices belong to the engine, so they must hang off voice_engine."""
    bad = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Attribute)
                and isinstance(node.value.value, ast.Name)
                and node.value.value.id == "self"
                and node.value.attr == "voice"
                and node.attr in ("listen", "speak", "input_devices", "devices")):
            bad.append(node.attr)
    assert bad == [], f"engine methods called through self.voice: {bad}"


def test_page_builder_method_still_exists(tree):
    """The agent-facing method name stays `voice`; only the engine attribute moved."""
    # The Qt classes live inside `if QMainWindow:` so they can degrade without PySide6.
    class_node = next(n for n in ast.walk(tree)
                      if isinstance(n, ast.ClassDef) and n.name == "MainWindow")
    methods = {n.name for n in class_node.body if isinstance(n, ast.FunctionDef)}
    assert "voice" in methods, "def voice(self) must remain, it builds the Voice page"


def test_page_list_still_binds_the_voice_builder(tree):
    """The navigation entry must still be ("Voice", self.voice)."""
    source = MAIN_WINDOW.read_text(encoding="utf-8")
    assert '("Voice",self.voice)' in source, "the page list entry changed unexpectedly"


def test_attribute_resolution_gives_back_the_method():
    """Minimal reproduction: after construction the attribute must be callable."""
    class Window:
        def voice(self):
            return "voice page"

        def __init__(self):
            self.voice_engine = object()  # engine stored separately

    window = Window()
    builders = [("Voice", window.voice)]
    assert callable(builders[0][1])
    assert builders[0][1]() == "voice page"


def test_the_old_naming_would_have_failed():
    """Documents *why* the fix exists, so nobody 'simplifies' it back."""
    class Window:
        def voice(self):
            return "voice page"

        def __init__(self):
            self.voice = object()  # the bug

    window = Window()
    with pytest.raises(TypeError):
        window.voice()
