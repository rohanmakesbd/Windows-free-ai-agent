"""Scan the source tree for credentials, local data, and other release blockers.

Usage:
    python scripts/secret_scan.py            # scan the repository
    python scripts/secret_scan.py --path X   # scan an extracted handoff copy
    python scripts/secret_scan.py --json     # machine-readable report

Exit code 0 = clean, 1 = findings, 2 = usage error.

This is a pattern-based guard, not a guarantee. It looks for high-signal shapes (provider key
prefixes, private key blocks, assignment of long secrets), forbidden file types, and indicators
of personal data. Findings never print the secret itself, only its position and a redacted hint.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TEXT_SUFFIXES = {".py", ".md", ".txt", ".ps1", ".spec", ".json", ".toml", ".cfg", ".ini",
                 ".yml", ".yaml", ".example", ".gitignore", ""}
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", "build",
             "dist", "node_modules", "user-data", "handoff", ".idea", ".vscode",
             "uploads", "validation-reports", ".update-rollback"}
FORBIDDEN_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".log", ".key", ".pem", ".p12", ".pfx",
                      ".zip", ".pyc", ".tmp"}
FORBIDDEN_NAMES = {".env", "secrets.json", "credentials.json", "id_rsa", "id_ed25519",
                   "portable.txt"}

# High-signal secret shapes. Deliberately specific to avoid flagging documentation.
PATTERNS = [
    ("private-key-block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("groq-key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}")),
    ("openrouter-key", re.compile(r"\bsk-or-v1-[A-Za-z0-9]{20,}")),
    ("openai-style-key", re.compile(r"\bsk-[A-Za-z0-9]{32,}")),
    ("cerebras-key", re.compile(r"\bcsk-[A-Za-z0-9]{20,}")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    # Assignment of something that looks like a real credential (not a placeholder).
    ("hardcoded-secret-assignment", re.compile(
        r"(?i)\b(api[_-]?key|secret|token|password|passwd)\b\s*[:=]\s*['\"][^'\"\s]{20,}['\"]")),
]

# Values that are obviously placeholders and must not be flagged.
ALLOWLIST = re.compile(
    r"(?i)(your[_-]?api[_-]?key|placeholder|example|dummy|fake|test-only|redacted|"
    r"<[^>]*>|\*\*\*|xxx+|changeme|not-a-real)")


def redact(text: str) -> str:
    text = text.strip()
    if len(text) <= 8:
        return "*" * len(text)
    return f"{text[:4]}…{text[-2:]} ({len(text)} chars)"


def iter_files(root: Path):
    for path in root.rglob("*"):
        if path.is_dir():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        yield path


def scan_text(path: Path, relative: Path):
    findings = []
    try:
        text = path.read_text(encoding="utf-8", errors="strict")
    except (UnicodeDecodeError, OSError):
        return findings
    for lineno, line in enumerate(text.splitlines(), 1):
        for name, pattern in PATTERNS:
            for match in pattern.finditer(line):
                value = match.group(0)
                if ALLOWLIST.search(value) or ALLOWLIST.search(line):
                    continue
                findings.append({
                    "type": "secret-pattern",
                    "rule": name,
                    "file": str(relative),
                    "line": lineno,
                    "hint": redact(value),
                })
    return findings


def scan(root: Path):
    findings = []
    scanned = 0
    for path in iter_files(root):
        relative = path.relative_to(root)
        if path.name in FORBIDDEN_NAMES:
            findings.append({"type": "forbidden-file", "file": str(relative),
                             "detail": "local secret/configuration file"})
            continue
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            findings.append({"type": "forbidden-file", "file": str(relative),
                             "detail": f"local data or build artifact ({path.suffix})"})
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name != ".gitignore":
            continue
        if path.stat().st_size > 2_000_000:
            continue
        scanned += 1
        findings.extend(scan_text(path, relative))
    return findings, scanned


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scan a tree for release blockers.")
    parser.add_argument("--path", default=".", help="tree to scan (default: current directory)")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    args = parser.parse_args(argv)

    root = Path(args.path).resolve()
    if not root.exists():
        print(f"error: {root} does not exist", file=sys.stderr)
        return 2
    findings, scanned = scan(root)

    if args.json:
        print(json.dumps({"root": str(root), "files_scanned": scanned,
                          "findings": findings, "clean": not findings}, indent=2))
    else:
        print(f"Scanned {scanned} text files under {root}")
        if not findings:
            print("CLEAN: no credentials, local databases, logs, or caches found.")
        else:
            print(f"FOUND {len(findings)} issue(s):")
            for item in findings:
                if item["type"] == "secret-pattern":
                    print(f"  [{item['rule']}] {item['file']}:{item['line']} -> {item['hint']}")
                else:
                    print(f"  [{item['type']}] {item['file']}: {item['detail']}")
    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
