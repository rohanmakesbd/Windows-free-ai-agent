"""Update manifest, signature verification, and SHA-256 integrity in one auditable place.

The manifest is the only document the updater trusts. It names the package, its SHA-256, the
minimum source/EXE version it can be applied to, and which mode it targets. Without a valid
signature the updater refuses to proceed unless the user has explicitly opted into unsigned
updates *and* the downloaded bytes matched the embedded checksum.

Threat model: an attacker who controls the release assets can replace the ZIP and the manifest.
They cannot forge the signature without the private key, which never leaves the developer's
machine. HTTPS alone is not treated as authenticity.
"""
from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from app import version as version_mod

MANIFEST_NAME = "update-manifest.json"
MANIFEST_SCHEMA = 1
SIGNING_KEY_ENV = "ROHAN_UPDATE_SIGNING_KEY"
SIGNING_PUBKEY_BASENAME = "update-signing-key.pub"
MODES = ("source", "exe")
_CRITICAL_PATHS = (
    "database/", "app.db", ".db", ".sqlite", "user-data/", "credentials",
    "browser_profiles/", "voice_models/", "logs/", "cache/",
)


class ManifestError(RuntimeError):
    """The manifest is missing, malformed, or contradicts itself."""


class SignatureError(RuntimeError):
    """The signature does not authenticate the manifest."""


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class UpdateManifest:
    schema: int
    version: str
    mode: str
    package: str
    package_size: int
    package_sha256: str
    notes: str = ""
    published_at: str = ""
    min_version: str = ""
    repository: str = ""
    tag: str = ""
    files: dict = field(default_factory=dict)

    # -- construction / parsing -------------------------------------------------------------
    @classmethod
    def from_dict(cls, data: dict) -> "UpdateManifest":
        if not isinstance(data, dict):
            raise ManifestError("Manifest must be a JSON object")
        schema = data.get("schema")
        if schema != MANIFEST_SCHEMA:
            raise ManifestError(
                f"Unsupported manifest schema {schema!r}; this build understands {MANIFEST_SCHEMA}.")
        version = str(data.get("version") or "")
        if version_mod.try_parse(version) is None:
            raise ManifestError(f"Manifest version is not semantic: {version!r}")
        mode = str(data.get("mode") or "")
        if mode not in MODES:
            raise ManifestError(f"Manifest mode must be one of {MODES}, not {mode!r}")
        package = str(data.get("package") or "")
        if (not package or "/" in package or "\\" in package or ":" in package
                or package.startswith(".") or package != Path(package).name):
            raise ManifestError("Manifest package must be a bare file name")
        digest = str(data.get("package_sha256") or "").lower()
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ManifestError("Manifest package_sha256 must be 64 hex characters")
        size = data.get("package_size")
        if not isinstance(size, int) or size <= 0:
            raise ManifestError("Manifest package_size must be a positive integer")
        min_version = str(data.get("min_version") or "")
        if min_version and version_mod.try_parse(min_version) is None:
            raise ManifestError("Manifest min_version is not semantic")
        files = data.get("files") or {}
        if not isinstance(files, dict):
            raise ManifestError("Manifest files must be an object of path -> sha256")
        for name, value in files.items():
            if not isinstance(name, str) or not isinstance(value, str):
                raise ManifestError("Manifest file entries must be text")
            lowered = name.lower().replace("\\", "/")
            if lowered in (".env", ".env.local", ".env.production") or lowered.startswith(".env."):
                raise ManifestError(
                    f"Manifest lists {name!r}; updates never touch local data, credentials, "
                    "browser profiles, voice models, logs, or caches.")
            for critical in _CRITICAL_PATHS:
                if critical in lowered:
                    raise ManifestError(
                        f"Manifest lists {name!r}; updates never touch local data, credentials, "
                        "browser profiles, voice models, logs, or caches.")
        return cls(
            schema=schema, version=version, mode=mode, package=package,
            package_size=size, package_sha256=digest,
            notes=str(data.get("notes") or ""),
            published_at=str(data.get("published_at") or ""),
            min_version=min_version,
            repository=str(data.get("repository") or ""),
            tag=str(data.get("tag") or ""),
            files={k: v.lower() for k, v in files.items()},
        )

    def to_dict(self) -> dict:
        return {
            "schema": self.schema,
            "version": self.version,
            "mode": self.mode,
            "package": self.package,
            "package_size": self.package_size,
            "package_sha256": self.package_sha256,
            "notes": self.notes,
            "published_at": self.published_at,
            "min_version": self.min_version,
            "repository": self.repository,
            "tag": self.tag,
            "files": dict(self.files),
        }

    def canonical_bytes(self) -> bytes:
        """Deterministic serialisation. This exact byte string is what gets signed."""
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":")).encode("utf-8")

    # -- checks ----------------------------------------------------------------------------
    def check_compatibility(self, running_version: str | None = None) -> None:
        """Refuse a manifest this build cannot honestly apply."""
        running = version_mod.try_parse(running_version or version_mod.APP_VERSION)
        target = version_mod.try_parse(self.version)
        if running is None or target is None:
            raise ManifestError("Cannot compare versions")
        if self.min_version:
            floor = version_mod.try_parse(self.min_version)
            if floor and running < floor:
                raise ManifestError(
                    f"This update requires version {floor} or newer; this is {running}.")
        if target <= running:
            raise ManifestError(f"Manifest version {target} is not newer than {running}.")

    def verify_package(self, package_path: Path) -> str:
        """Check size and SHA-256. Returns the digest that matched."""
        path = Path(package_path)
        if not path.is_file():
            raise ManifestError("Update package is missing")
        actual_size = path.stat().st_size
        if actual_size != self.package_size:
            raise ManifestError(
                f"Package size mismatch: expected {self.package_size}, got {actual_size}.")
        actual = sha256_file(path)
        if actual != self.package_sha256:
            raise ManifestError(
                f"Package SHA-256 mismatch: expected {self.package_sha256[:16]}..., "
                f"got {actual[:16]}...")
        return actual


# -- signature -------------------------------------------------------------------------------
def _crypto():
    """Import cryptography lazily so a missing optional dependency degrades gracefully."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
    except ImportError as exc:  # pragma: no cover - exercised only without the dependency
        raise SignatureError(
            "Signature verification needs the 'cryptography' package "
            "(pip install -r requirements.txt). Update installation is blocked until it is "
            "available.") from exc
    return ec, hashes, serialization, InvalidSignature


def default_public_key_path() -> Path:
    return Path(__file__).resolve().parent / "keys" / SIGNING_PUBKEY_BASENAME


def load_public_key_pem(path: Path | None = None) -> bytes | None:
    target = Path(path) if path else default_public_key_path()
    try:
        return target.read_bytes()
    except OSError:
        return None


def sign_manifest(manifest_dict_or_bytes, private_key_pem: bytes) -> str:
    """Sign a manifest. Used by release tooling only; the app never holds a private key."""
    ec, hashes, serialization, _ = _crypto()
    raw = (manifest_dict_or_bytes.canonical_bytes()
           if isinstance(manifest_dict_or_bytes, UpdateManifest)
           else bytes(manifest_dict_or_bytes))
    key = serialization.load_pem_private_key(private_key_pem, password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise SignatureError("Signing key must be an EC private key")
    signature = key.sign(raw, ec.ECDSA(hashes.SHA256()))
    return "base64:" + base64.b64encode(signature).decode("ascii")


def verify_manifest_signature(manifest: UpdateManifest, signature_text: str,
                             public_key_pem: bytes | None) -> None:
    """Raise SignatureError unless ``signature_text`` authenticates the manifest."""
    if not public_key_pem:
        raise SignatureError(
            "No update signing public key is bundled with this build, so authenticity cannot "
            "be verified. Unsigned updates are disabled.")
    text = (signature_text or "").strip()
    if not text:
        raise SignatureError("The release has no manifest signature.")
    if text.startswith("base64:"):
        text = text[len("base64:"):]
    try:
        signature = base64.b64decode(text, validate=True)
    except (ValueError, TypeError):
        raise SignatureError("The manifest signature is not valid base64.") from None
    ec, hashes, serialization, InvalidSignature = _crypto()
    try:
        key = serialization.load_pem_public_key(public_key_pem)
    except (ValueError, TypeError):
        raise SignatureError("The bundled update public key cannot be read.") from None
    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise SignatureError("The bundled update public key is not an EC key.")
    try:
        key.verify(signature, manifest.canonical_bytes(), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise SignatureError(
            "Signature verification failed: the manifest was not signed by the project's "
            "update key. The update was discarded.") from None


@dataclass
class VerificationOutcome:
    verified_signature: bool
    verified_digest: bool
    digest: str
    warnings: list[str] = field(default_factory=list)

    def describe(self) -> str:
        if self.verified_signature:
            return "Signature verified and SHA-256 matched."
        return "Unsigned update accepted because signatures are unavailable on this build."


def verify_update(manifest: UpdateManifest, package_path: Path, signature_text: str | None,
                  public_key_pem: bytes | None, allow_unsigned: bool = False) -> VerificationOutcome:
    """Run the full integrity gate. Raises on anything that must stop an install."""
    digest = manifest.verify_package(package_path)  # always required
    warnings: list[str] = []
    if not public_key_pem:
        # No key in the build at all: authenticity can never be established, so this is refused
        # even when the user has enabled unsigned updates. A missing key means a broken or
        # tampered build, not a release that happened to skip signing.
        raise SignatureError(
            "This build has no update signing public key, so no update can be authenticated. "
            "Reinstall from a trusted package.")
    try:
        verify_manifest_signature(manifest, signature_text or "", public_key_pem)
        return VerificationOutcome(True, True, digest)
    except SignatureError as exc:
        if not allow_unsigned:
            raise
        warnings.append(str(exc))
        warnings.append("Proceeding without signature verification because the user enabled "
                        "unsigned updates. Only the SHA-256 was checked.")
        return VerificationOutcome(False, True, digest, warnings)


def manifest_from_release_notes(notes: str, **overrides) -> UpdateManifest:
    """Build a manifest for tests/tooling from notes plus explicit values."""
    payload = {
        "schema": MANIFEST_SCHEMA,
        "version": overrides["version"],
        "mode": overrides.get("mode", "exe"),
        "package": overrides["package"],
        "package_size": overrides["package_size"],
        "package_sha256": overrides["package_sha256"],
        "notes": notes,
        "published_at": overrides.get("published_at", ""),
        "min_version": overrides.get("min_version", ""),
        "repository": overrides.get("repository", ""),
        "tag": overrides.get("tag", ""),
        "files": overrides.get("files", {}),
    }
    return UpdateManifest.from_dict(payload)
