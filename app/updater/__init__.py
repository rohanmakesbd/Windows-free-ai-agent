"""In-app update system: GitHub Releases as the primary distribution channel.

The public surface is small on purpose:

    from app.updater import UpdateEngine, GitHubReleaseClient, running_mode
    engine = UpdateEngine(data_dir())
    result = engine.check()
    if result.has_update: outcome = engine.install(result.latest)

Nothing here opens a browser, and nothing here needs a GitHub token.
"""
from app.updater.engine import STAGE_ORDER, StageResult, UpdateEngine, UpdateOutcome
from app.updater.github import (
    GitHubReleaseClient,
    ReleaseAsset,
    ReleaseInfo,
    UpdateCache,
    UpdateCheckResult,
    detect_repository,
    normalise_repo_slug,
    select_assets,
)
from app.updater.manifest import (
    UpdateManifest,
    load_public_key_pem,
    sha256_file,
    verify_update,
)
from app.updater.modes import health_check, install_root, running_mode
from app.updater.staging import StagingError, inspect_archive, stage_package, verify_staged

__all__ = [
    "GitHubReleaseClient", "ReleaseAsset", "ReleaseInfo", "STAGE_ORDER", "StageResult",
    "StagingError", "UpdateCache", "UpdateCheckResult", "UpdateEngine", "UpdateManifest",
    "UpdateOutcome", "detect_repository", "health_check", "inspect_archive", "install_root",
    "load_public_key_pem", "normalise_repo_slug", "running_mode", "select_assets",
    "sha256_file", "stage_package", "verify_staged", "verify_update",
]
