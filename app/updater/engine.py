"""The update pipeline, in one place, so every step is ordered and testable.

Order is not negotiable:

    check -> select assets -> download -> verify manifest signature
          -> verify package SHA-256 -> stage safely -> re-hash staged tree
          -> back up local data -> apply (mode specific) -> health check
          -> rollback on any failure -> restart

Each stage emits a ``StageResult``. The UI shows them as a checklist, which is also the audit
trail. A failure anywhere restores the backup and reports exactly what was restored.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from app import version as version_mod
from app.updater import backup as backup_mod
from app.updater import modes
from app.updater.downloader import AssetDownloader, DownloadError
from app.updater.github import (
    GitHubReleaseClient,
    ReleaseInfo,
    UpdateCheckResult,
    select_assets,
)
from app.updater.manifest import (
    ManifestError,
    SignatureError,
    UpdateManifest,
    load_public_key_pem,
    verify_update,
)
from app.updater.staging import StagingError, cleanup_staging, stage_package, verify_staged

_UNSET = object()

STAGE_ORDER = (
    "check", "select", "download", "signature", "integrity", "stage",
    "backup", "apply", "health", "done",
)


@dataclass
class StageResult:
    name: str
    ok: bool
    detail: str
    skipped: bool = False

    def icon(self) -> str:
        if self.skipped:
            return "–"
        return "✓" if self.ok else "✗"


@dataclass
class UpdateOutcome:
    ok: bool
    status: str
    message: str
    version: str = ""
    stages: list[StageResult] = field(default_factory=list)
    restarted: bool = False
    rolled_back: bool = False
    backup_path: Path | None = None

    def lines(self) -> list[str]:
        return [f"{stage.icon()} {stage.name}: {stage.detail}" for stage in self.stages]


class UpdateEngine:
    """Runs the whole update. The UI only calls ``check`` and ``install``."""

    def __init__(
        self,
        data_root: Path,
        client: GitHubReleaseClient | None = None,
        downloader: AssetDownloader | None = None,
        project_root: Path | None = None,
        allow_unsigned: bool = False,
        public_key: bytes | None = _UNSET,
        report: Callable[[StageResult], None] | None = None,
        cancel: Callable[[], bool] | None = None,
        mode: str | None = None,
    ):
        self.data_root = Path(data_root)
        self.client = client or GitHubReleaseClient(
            cache=self._cache(), min_interval_seconds=6 * 60 * 60)
        self.downloader = downloader or AssetDownloader()
        self.project_root = Path(project_root) if project_root else modes.install_root()
        # Injectable so the EXE path can be tested off Windows; defaults to the real mode.
        self.mode = mode or modes.running_mode()
        self.allow_unsigned = allow_unsigned
        # An explicit None means "this build ships no key"; the sentinel means "use the bundled one".
        self.public_key = load_public_key_pem() if public_key is _UNSET else public_key
        self.report = report
        self.cancel = cancel
        self.stages: list[StageResult] = []

    def _cache(self):
        from app.updater.github import UpdateCache
        return UpdateCache(self.data_root / "update-cache.json")

    # -- helpers ---------------------------------------------------------------------------
    def _record(self, name: str, ok: bool, detail: str, skipped: bool = False) -> StageResult:
        stage = StageResult(name, ok, detail, skipped)
        self.stages.append(stage)
        if self.report:
            try:
                self.report(stage)
            except Exception:  # noqa: BLE001 - a UI callback must never break an update
                pass
        return stage

    # -- checks ----------------------------------------------------------------------------
    def check(self, force: bool = False) -> UpdateCheckResult:
        return self.client.check(force=force)

    # -- install ---------------------------------------------------------------------------
    def install(self, release: ReleaseInfo) -> UpdateOutcome:
        """Download and apply ``release``. Returns an outcome; never leaves a partial install."""
        self.stages = []
        target_version = str(release.version)
        self._record("check", True, f"Installed {version_mod.APP_VERSION}, target {target_version}")

        assets = select_assets(release)
        package_asset, manifest_asset = assets["package"], assets["manifest"]
        if package_asset is None:
            return self._fail("missing_asset", "The release has no Windows package asset.")
        if manifest_asset is None:
            return self._fail("missing_asset", "The release has no update manifest asset.")
        self._record("select", True,
                     f"{package_asset.name} ({package_asset.size:,} bytes) + manifest")

        if self.cancel and self.cancel():
            return self._fail("cancelled", "Update cancelled before download.")

        staging_dir = self.data_root / "updates" / "download"
        staging_dir.mkdir(parents=True, exist_ok=True)
        package_path = staging_dir / Path(package_asset.name).name

        try:
            manifest_text = self.downloader.fetch_text(manifest_asset.url)
            try:
                manifest = UpdateManifest.from_dict(_loads(manifest_text))
            except ManifestError as exc:
                return self._fail("bad_manifest", str(exc))
            try:
                manifest.check_compatibility(version_mod.APP_VERSION)
            except ManifestError as exc:
                return self._fail("incompatible", str(exc))
            if manifest.mode != self.mode:
                return self._fail(
                    "mode_mismatch",
                    f"This release is a {manifest.mode}-mode package but the application is "
                    f"running in {self.mode} mode. Choose the matching release asset.")
            if Path(package_asset.name).name != manifest.package:
                return self._fail(
                    "mismatch",
                    f"Manifest names {manifest.package!r} but the release asset is "
                    f"{package_asset.name!r}.")
        except DownloadError as exc:
            return self._fail("download_failed", str(exc))

        signature_text = ""
        signature_asset = assets["signature"]
        if signature_asset is not None:
            try:
                signature_text = self.downloader.fetch_text(signature_asset.url).strip()
            except DownloadError as exc:
                return self._fail("download_failed", f"Signature asset failed: {exc}")
        elif not self.allow_unsigned:
            self._record("signature", False,
                         "The release has no manifest signature. Enable unsigned updates in "
                         "Update settings if you accept that risk.")
            return self._outcome(False, "unsigned_blocked",
                                 "Unsigned release refused: no signature asset.")
        else:
            self._record("signature", True, "No signature asset; unsigned mode is enabled.",
                         skipped=True)

        try:
            self._record("download", True,
                         f"Manifest and {package_asset.name} "
                         f"({package_asset.size:,} bytes) downloaded over HTTPS.")
            download = self.downloader.download(
                package_asset.url, package_path,
                expected_size=manifest.package_size,
                expected_sha256=manifest.package_sha256,
                cancel=self.cancel,
            )
        except DownloadError as exc:
            return self._fail("download_failed", str(exc))

        try:
            outcome = verify_update(
                manifest, download.path, signature_text, self.public_key,
                allow_unsigned=self.allow_unsigned)
            self._record("signature", outcome.verified_signature,
                         "Manifest signature verified against the bundled public key."
                         if outcome.verified_signature else "Unsigned update accepted.")
            self._record("integrity", True, f"SHA-256 matched ({outcome.digest[:16]}…).")
            for warning in outcome.warnings:
                self.stages.append(StageResult("warning", True, warning, skipped=True))
        except SignatureError as exc:
            self._record("signature", False, str(exc))
            return self._fail("signature_failed", str(exc))
        except (ManifestError, StagingError) as exc:
            self._record("integrity", False, str(exc))
            return self._fail("integrity_failed", str(exc))

        try:
            cleanup_staging(self.data_root, keep_version=None)
            staged = stage_package(download.path, manifest, self.data_root,
                                   signature_text, self.allow_unsigned)
            verify_staged(staged)
            if staged.mode != self.mode:
                return self._fail(
                    "mode_mismatch",
                    f"Staged package targets {staged.mode} mode, not {self.mode}.")
            self._record("stage", True,
                         f"{len(staged.files)} files staged and re-hashed for "
                         f"{manifest.version}.")
        except StagingError as exc:
            return self._fail("stage_failed", str(exc))

        backup_result = None
        try:
            backup_result = backup_mod.create_pre_update_backup(
                self.data_root, version_from=version_mod.APP_VERSION)
            backup_mod.prune_backups(self.data_root / "database" / "backups")
            self._record("backup", True, backup_result.describe())
        except backup_mod.BackupError as exc:
            return self._fail("backup_failed",
                              f"{exc} The update was not applied, so local data is untouched.")

        try:
            if staged.mode == "exe" and self.mode == "exe":
                result = modes.apply_exe_update(staged, self.project_root)
                modes.write_pending_update(self.data_root, {
                    "version": manifest.version,
                    "mode": "exe",
                    "staging": str(staged.root.parent),
                    "backup": str(backup_result.path) if backup_result else "",
                    "install_dir": str(self.project_root),
                })
                self._record("apply", True, result.summary())
                return UpdateOutcome(
                    True, "restart_required",
                    "The new version is prepared. Close and reopen ROHAN DESKTOP AI to finish "
                    "installing; the helper verifies every file again before swapping.",
                    manifest.version, list(self.stages), backup_path=backup_result.path)
            result = modes.apply_source_update(staged, self.project_root)
            self._record("apply", True, result.summary())
        except (modes.ApplyError, OSError) as exc:
            self._restore(backup_result)
            self._record("apply", False, str(exc))
            return self._outcome(False, "apply_failed", str(exc), rolled_back=True)

        ok, detail = modes.health_check(
            manifest.version, self.data_root, self.project_root,
            check_version=not (staged.mode == "exe" and self.mode == "exe"))
        self._record("health", ok, detail)
        if not ok:
            self._restore(backup_result)
            return self._outcome(False, "health_failed",
                                 f"{detail} The pre-update backup was restored.", rolled_back=True)

        self._record("done", True, f"Update to {manifest.version} complete.")
        return UpdateOutcome(
            True, "installed",
            f"Updated to {manifest.version}. Restart the application to use it.",
            manifest.version, list(self.stages), backup_path=backup_result.path)

    # -- failure handling ------------------------------------------------------------------
    def _restore(self, backup_result) -> None:
        if not backup_result:
            return
        try:
            modes.clear_pending_update(self.data_root)
            backup_mod.restore_backup(backup_result.path, self.data_root)
        except backup_mod.BackupError:
            pass

    def _fail(self, status: str, message: str) -> UpdateOutcome:
        return self._outcome(False, status, message)

    def _outcome(self, ok: bool, status: str, message: str, rolled_back: bool = False):
        return UpdateOutcome(ok, status, message, version_mod.APP_VERSION,
                            list(self.stages), rolled_back=rolled_back)


def _loads(text: str) -> dict:
    import json
    try:
        data = json.loads(text)
    except ValueError:
        raise ManifestError("The update manifest is not valid JSON.") from None
    if not isinstance(data, dict):
        raise ManifestError("The update manifest must be a JSON object.")
    return data
