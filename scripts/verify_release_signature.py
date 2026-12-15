"""Verify a generated update manifest against the public key shipped with the app."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.updater.manifest import (  # noqa: E402
    ManifestError,
    SignatureError,
    UpdateManifest,
    load_public_key_pem,
    verify_manifest_signature,
)


def verify_assets(manifest_path: Path, signature_path: Path,
                  public_key_path: Path | None = None) -> None:
    """Raise ValueError unless the signature matches the app's trusted public key."""
    try:
        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = UpdateManifest.from_dict(manifest_data)
        signature = signature_path.read_text(encoding="utf-8").strip()
        public_key = load_public_key_pem(public_key_path)
        verify_manifest_signature(manifest, signature, public_key)
    except (OSError, json.JSONDecodeError, ManifestError, SignatureError) as exc:
        raise ValueError(f"Release signature verification failed: {exc}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("release-assets/update-manifest.json"))
    parser.add_argument("--signature", type=Path, default=Path("release-assets/update-manifest.sig"))
    parser.add_argument("--public-key", type=Path, default=None,
                        help="Override the bundled public key (for tests only).")
    args = parser.parse_args(argv)
    try:
        verify_assets(args.manifest, args.signature, args.public_key)
    except ValueError as exc:
        parser.error(str(exc))
    print("Update manifest signature matches the public key shipped with the app.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
