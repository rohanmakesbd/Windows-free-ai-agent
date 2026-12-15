from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "installer.iss"
WORKFLOW = ROOT / ".github" / "workflows" / "windows-release.yml"


def test_installer_is_a_per_user_x64_setup_with_shortcuts_and_uninstall():
    text = INSTALLER.read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in text
    assert "ArchitecturesAllowed=x64" in text
    assert "DefaultDirName={localappdata}\\Programs\\ROHAN_DESKTOP_AI" in text
    assert 'Source: "dist\\ROHAN_DESKTOP_AI\\*"' in text
    assert "{autoprograms}" in text
    assert "{autodesktop}" in text
    assert "Uninstallable=yes" in text
    assert "postinstall" in text
    assert "SetupIconFile=" not in text  # no app.ico is checked in; use Inno Setup's default icon


def test_release_workflow_builds_and_publishes_installer_and_keeps_updater_zip():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "choco install innosetup" in text
    assert "Build Windows installer" in text
    assert '"/DAppVersion=${{ steps.version.outputs.version }}"' in text
    assert "ROHAN_DESKTOP_AI-${{ steps.version.outputs.version }}-Setup.exe" in text
    assert "ROHAN_DESKTOP_AI-${{ steps.meta.outputs.version }}-Setup.exe" in text
    # Preserve the ZIP contract used by the in-app updater.
    assert "ROHAN_DESKTOP_AI-${{ steps.meta.outputs.version }}-windows-x64.zip" in text
    # Current major versions run on Node 24 and avoid the Node 20 deprecation warning.
    assert "actions/checkout@v7" in text
    assert "actions/setup-python@v7" in text
    assert text.count("actions/upload-artifact@v7") == 2
    assert "actions/download-artifact@v8" in text
    assert "actions/upload-artifact@v4" not in text
    # Keep the release payload rooted at its files: the publisher reads update-manifest.json
    # from its artifact root.
    assert 'path: release-assets/*' in text
    # A published release is the normal download path for users, so publishing is on by default.
    assert 'default: true' in text
    assert '[Download the Windows installer (.exe)]($url)' in text
    assert 'UPDATE_SIGNING_KEY: ${{ secrets.UPDATE_SIGNING_KEY }}' in text
    assert '[System.IO.File]::WriteAllText($keyPath, $env:UPDATE_SIGNING_KEY)' in text
    assert '[System.IO.File]::WriteAllText($keyPath, "${{ secrets.UPDATE_SIGNING_KEY }}")' not in text
    # Empty release lists are valid API responses; do not use `gh release view`'s expected 404.
    assert 'gh api "repos/${{ github.repository }}/releases?per_page=100" --paginate --jq' in text
    guard = text.split("- name: Guard against re-publishing an existing release", 1)[1].split(
        "- name: Publish the GitHub Release", 1
    )[0]
    assert 'gh release view "${{ steps.meta.outputs.tag }}"' not in guard


def test_installer_artifact_downloads_as_a_plain_exe_not_a_zip():
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["build"]["steps"]
    upload = next(s for s in steps if s.get("name") == "Upload Windows installer for testing")
    # upload-artifact zips its payload unless archive is false, which accepts exactly one file.
    assert upload["with"]["archive"] is False
    assert upload["with"]["path"] == (
        "installer-output/ROHAN_DESKTOP_AI-${{ steps.version.outputs.version }}-Setup.exe"
    )


def test_user_docs_make_setup_exe_the_normal_install_path():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    installation = (ROOT / "docs" / "INSTALLATION.md").read_text(encoding="utf-8")
    assert "ROHAN_DESKTOP_AI-<version>-Setup.exe" in readme
    assert "Double-click the `Setup.exe`" in readme
    assert "Download `ROHAN_DESKTOP_AI-<version>-Setup.exe`" in installation
    assert "downloads as a plain `.exe`" in installation
