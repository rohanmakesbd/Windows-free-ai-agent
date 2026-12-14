"""Streaming download of release assets with integrity checks and no browser involvement.

Everything lands in a staging folder under the user's data directory. Partial files are written to
``*.part`` and only renamed when the size and digest match, so a cancelled or interrupted download
can never be mistaken for a good package.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx

from app.updater.manifest import sha256_file

CHUNK = 1 << 16
MAX_DOWNLOAD_BYTES = 512 * 1024 * 1024  # A desktop app package will never approach this.


class DownloadError(RuntimeError):
    """A download failed or did not match expectations."""


@dataclass
class DownloadResult:
    path: Path
    size: int
    sha256: str
    from_cache: bool = False


class AssetDownloader:
    """Download one asset, with progress reporting and hard safety limits."""

    def __init__(self, client: httpx.Client | None = None, timeout: float = 30.0):
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=6.0),
            headers={"User-Agent": "ROHAN-DESKTOP-AI-Updater"},
            follow_redirects=True,
        )

    def download(
        self,
        url: str,
        destination: Path,
        expected_size: int | None = None,
        expected_sha256: str | None = None,
        progress: Callable[[int, int], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> DownloadResult:
        """Fetch ``url`` to ``destination``. Raises DownloadError on any mismatch."""
        if not url.startswith("https://"):
            raise DownloadError("Refusing a non-HTTPS update URL.")
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if expected_size and expected_size > MAX_DOWNLOAD_BYTES:
            raise DownloadError("Update asset is larger than this build will download.")

        partial = destination.with_suffix(destination.suffix + ".part")
        written = 0
        try:
            with self.client.stream("GET", url) as response:
                if response.status_code in (403, 404):
                    raise DownloadError(
                        f"GitHub refused the asset download (HTTP {response.status_code}). "
                        "The release may be incomplete.")
                if response.status_code >= 400:
                    raise DownloadError(f"Asset download failed (HTTP {response.status_code}).")
                declared = _int_or_none(response.headers.get("Content-Length"))
                total = declared or expected_size or 0
                with partial.open("wb") as handle:
                    for block in response.iter_bytes(CHUNK):
                        if cancel and cancel():
                            raise DownloadError("Update download cancelled by the user.")
                        written += len(block)
                        if written > MAX_DOWNLOAD_BYTES:
                            raise DownloadError("Download exceeded the safety limit.")
                        handle.write(block)
                        if progress:
                            progress(written, total)
        except httpx.TransportError:
            _unlink(partial)
            raise DownloadError("Network error while downloading the update.") from None
        except DownloadError:
            _unlink(partial)
            raise
        except OSError:
            _unlink(partial)
            raise DownloadError("Could not write the update to the staging folder.") from None

        if expected_size and written != expected_size:
            _unlink(partial)
            raise DownloadError(
                f"Downloaded {written} bytes but the release declares {expected_size}.")
        digest = sha256_file(partial)
        if expected_sha256 and digest.lower() != expected_sha256.lower():
            _unlink(partial)
            raise DownloadError(
                "The downloaded file did not match its SHA-256. The update was discarded.")
        partial.replace(destination)
        return DownloadResult(destination, written, digest)

    def fetch_text(self, url: str, limit: int = 256 * 1024) -> str:
        """Fetch a small text asset (manifest, signature, checksum) with a size cap."""
        if not url.startswith("https://"):
            raise DownloadError("Refusing a non-HTTPS update URL.")
        try:
            response = self.client.get(url)
        except httpx.TransportError:
            raise DownloadError("Network error while fetching update metadata.") from None
        if response.status_code >= 400:
            raise DownloadError(f"Metadata download failed (HTTP {response.status_code}).")
        body = response.content
        if len(body) > limit:
            raise DownloadError("Update metadata is unexpectedly large; it was rejected.")
        try:
            return body.decode("utf-8")
        except UnicodeDecodeError:
            raise DownloadError("Update metadata is not valid UTF-8 text.") from None


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _int_or_none(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
