from pathlib import Path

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
    assert "actions/upload-artifact@v4" in text
    # Keep artifact payloads rooted at their files: the publisher reads update-manifest.json
    # from its artifact root, and the installer artifact should expose Setup.exe at its root.
    assert 'path: release-assets/*' in text
    assert 'path: installer-artifact/*' in text
    assert 'Copy-Item $installer, $checksum -Destination "installer-artifact/"' in text


def test_user_docs_make_setup_exe_the_normal_install_path():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    installation = (ROOT / "docs" / "INSTALLATION.md").read_text(encoding="utf-8")
    assert "ROHAN_DESKTOP_AI-<version>-Setup.exe" in readme
    assert "Double-click the `Setup.exe`" in readme
    assert "Download `ROHAN_DESKTOP_AI-<version>-Setup.exe`" in installation
    assert "artifact-download wrapper" in installation
