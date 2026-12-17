"""Fail when a PyInstaller distribution is missing the update verification key.

Run after the one-folder build:
    python scripts/check_packaged_update_key.py --dist-dir dist/ROHAN_DESKTOP_AI
"""
from __future__ import annotations

import argparse
from pathlib import Path

KEY_RELATIVE_PATH = Path("app") / "updater" / "keys" / "update-signing-key.pub"


def check_packaged_update_key(dist_dir: Path) -> Path:
    """Return the bundled key path, or fail clearly if the package omitted it."""
    key_path = Path(dist_dir) / KEY_RELATIVE_PATH
    if not key_path.is_file():
        raise FileNotFoundError(
            f"PyInstaller output is missing the bundled update signing public key: {key_path}")
    if not key_path.stat().st_size:
        raise FileNotFoundError(f"Bundled update signing public key is empty: {key_path}")
    return key_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist-dir", type=Path, default=Path("dist/ROHAN_DESKTOP_AI"),
                        help="PyInstaller one-folder output directory")
    args = parser.parse_args(argv)
    key_path = check_packaged_update_key(args.dist_dir)
    print(f"Bundled update signing public key found: {key_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
