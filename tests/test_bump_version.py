"""Pure release decision logic and the automatic-tag workflow contract."""
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bump_version  # noqa: E402


def test_equal_current_and_latest_get_a_patch_bump():
    assert bump_version.decide_next_version("0.1.2", ["v0.1.2"]) == "0.1.3"


def test_behind_current_moves_after_the_latest_published_release():
    assert bump_version.decide_next_version("0.1.1", ["v0.1.2", "v0.1.0"]) == "0.1.3"


def test_current_already_ahead_preserves_manual_minor_or_major_edit():
    assert bump_version.decide_next_version("0.2.0", ["v0.1.9", "not-a-tag"]) == "0.2.0"
    assert bump_version.decide_next_version("1.0.0", ["v0.9.9"]) == "1.0.0"


def test_an_existing_current_tag_forces_a_patch_even_if_release_api_lags():
    assert bump_version.decide_next_version("0.2.0", ["v0.1.9"], current_tag_exists=True) == "0.2.1"


def test_repository_identity_is_parsed_from_github_remote():
    assert bump_version._repo_from_remote("git@github.com:owner/project.git") == "owner/project"
    assert bump_version._repo_from_remote("https://github.com/owner/project") == "owner/project"


def test_auto_tag_workflow_has_narrow_trigger_and_write_permission():
    workflow = yaml.safe_load((ROOT / ".github/workflows/auto-tag-release.yml").read_text())
    triggers = workflow.get("on") or workflow.get(True)
    assert triggers["push"]["branches"] == ["main"]
    assert set(triggers["push"]["paths"]) == {"app/**", "tests/**", "app/version.py"}
    assert workflow["permissions"] == {"contents": "write"}
    text = (ROOT / ".github/workflows/auto-tag-release.yml").read_text()
    assert "[skip ci]" in text
    assert "fetch-depth: 0" in text
    assert "github-actions[bot]" in text
    assert "git push origin HEAD:main \"v${VERSION}\"" in text
    assert "gh api" not in text  # lookup belongs in the tested Python script
