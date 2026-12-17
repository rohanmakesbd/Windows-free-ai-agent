"""Free-text approval is a local one-shot decision, never a fresh model instruction."""
from app.core.pending_action import PendingActionSession, approval_decision


def test_approval_phrases_include_bengali_and_english_forms():
    for phrase in ("yes", "হ্যাঁ", "অনুমোদন করেছি", "ok", "approved", "go ahead", "করো"):
        assert approval_decision(phrase + "!") == "approve"
    for phrase in ("না", "বাতিল", "cancel", "no"):
        assert approval_decision(phrase + ".") == "cancel"


def test_proposal_then_bengali_free_text_approval_executes_original_action_once():
    executed = []
    session = PendingActionSession()
    original_action = {"tool": "desktop.app.launch", "name": "Chrome"}
    session.store(original_action)

    assert session.consume(
        "অনুমোদন করেছি",
        lambda action: executed.append(action),
        lambda action: executed.append(("cancelled", action)),
    )
    assert executed == [original_action]
    assert session.action is None

    # A later affirmative message cannot replay the action.
    assert not session.consume("yes", executed.append, lambda action: None)
    assert executed == [original_action]


def test_unrelated_text_clears_stale_pending_action():
    session = PendingActionSession("old action")
    assert not session.consume("open a different app", lambda action: None, lambda action: None)
    assert session.action is None
