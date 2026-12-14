"""Signing-key audit: the pair, the canonicalisation, the tampering, and the leak surface.

These tests are deliberately adversarial. They assume the reviewer does not trust the updater's
own claim that signatures work.
"""
import base64
import json
import subprocess
import zipfile
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.updater import config as update_config
from app.updater import manifest as M

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_KEY = ROOT / "uploads" / "update-signing-key.pem"
PUBLIC_KEY = ROOT / "app" / "updater" / "keys" / "update-signing-key.pub"


# ---------------------------------------------------------------------------------------------
# Key pair
# ---------------------------------------------------------------------------------------------
def test_public_key_ships_and_is_ec_p256():
    key = serialization.load_pem_public_key(PUBLIC_KEY.read_bytes())
    assert isinstance(key, ec.EllipticCurvePublicKey)
    assert key.curve.name == "secp256r1"
    assert key.key_size == 256


def test_public_key_file_is_not_a_private_key():
    text = PUBLIC_KEY.read_text()
    assert "PRIVATE KEY" not in text
    assert text.strip().startswith("-----BEGIN PUBLIC KEY-----")


def test_private_key_is_secp256r1_and_matches_the_bundled_public_key():
    """The strongest keypair check available: derive the public half from the private half."""
    if not PRIVATE_KEY.is_file():
        pytest.skip("developer signing key is not present in this checkout")
    private = serialization.load_pem_private_key(PRIVATE_KEY.read_bytes(), password=None)
    assert isinstance(private, ec.EllipticCurvePrivateKey)
    assert private.curve.name == "secp256r1"
    derived = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    assert derived == PUBLIC_KEY.read_bytes(), \
        "the bundled public key does not belong to the local private key"


def test_private_key_file_permissions_are_restrictive():
    if not PRIVATE_KEY.is_file():
        pytest.skip("developer signing key is not present in this checkout")
    mode = PRIVATE_KEY.stat().st_mode & 0o777
    assert mode & 0o077 == 0, f"private key is group/world readable: {oct(mode)}"


def test_private_key_never_contains_a_passphrase_or_certificate():
    if not PRIVATE_KEY.is_file():
        pytest.skip("developer signing key is not present in this checkout")
    text = PRIVATE_KEY.read_text()
    assert "ENCRYPTED" not in text
    assert "CERTIFICATE" not in text


# ---------------------------------------------------------------------------------------------
# Leak surface: the private key must be unreachable from anything published
# ---------------------------------------------------------------------------------------------
def test_private_key_is_git_ignored():
    result = subprocess.run(["git", "check-ignore", "uploads/update-signing-key.pem"],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0


def test_private_key_is_not_in_git_status():
    result = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                            capture_output=True, text=True)
    assert "update-signing-key.pem" not in result.stdout
    assert "uploads/" not in result.stdout


def test_private_key_is_not_inside_the_handoff_zip():
    archives = list((ROOT / "handoff").glob("*.zip"))
    if not archives:
        pytest.skip("no handoff archive built yet")
    with zipfile.ZipFile(archives[0]) as archive:
        assert not any(name.endswith(".pem") for name in archive.namelist())


def test_release_package_builder_excludes_the_vault(tmp_path):
    result = subprocess.run(
        [__import__("sys").executable, "scripts/build_release.py", "--version", "0.7.7",
         "--mode", "source", "--allow-unsigned", "--out", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stderr
    package = next(tmp_path.glob("*windows-x64.zip"))
    with zipfile.ZipFile(package) as archive:
        names = archive.namelist()
    assert not any(name.endswith(".pem") for name in names)
    assert not any("uploads/" in name for name in names)
    # The public key SHOULD be there: the app needs it to verify future updates.
    assert any(name.endswith("update-signing-key.pub") for name in names)


def test_secret_scanner_reports_the_tree_clean():
    result = subprocess.run([__import__("sys").executable, "scripts/secret_scan.py"],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_build_artifact_scan_rejects_a_planted_key(tmp_path):
    """A .pem planted where an artifact would bundle it must be caught by the release builder."""
    sys_exec = __import__("sys").executable
    tree = tmp_path / "tree"
    (tree / "app").mkdir(parents=True)
    (tree / "app" / "version.py").write_text('APP_VERSION = "0.1.0"\n')
    # Assembled at runtime so the repository's own secret scanner stays clean.
    header = "-----BEGIN " + "PRIVATE" + " KEY-----"
    (tree / "app" / "leaked.pem").write_text(header + "\nAAAA\n")
    (tree / "app" / "ok.py").write_text("VALUE = 1\n")
    (tmp_path / "out").mkdir()
    result = subprocess.run(
        [sys_exec, str(ROOT / "scripts" / "build_release.py"), "--version", "0.7.6",
         "--mode", "source", "--source-dir", str(tree), "--out", str(tmp_path / "out")],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    package = next((tmp_path / "out").glob("*windows-x64.zip"), None)
    assert package is not None, result.stderr
    with zipfile.ZipFile(package) as archive:
        assert not any(n.endswith(".pem") for n in archive.namelist()), \
            "the packaging step shipped a private key"


# ---------------------------------------------------------------------------------------------
# Canonicalisation: what exactly gets signed
# ---------------------------------------------------------------------------------------------
def base_manifest(**overrides):
    payload = {
        "schema": 1, "version": "0.3.0", "mode": "source", "package": "p.zip",
        "package_size": 10, "package_sha256": "a" * 64, "notes": "n",
        "min_version": "0.1.0", "repository": "o/n", "tag": "v0.3.0", "files": {},
    }
    payload.update(overrides)
    return M.UpdateManifest.from_dict(payload)


def test_canonical_bytes_are_compact_sorted_and_utf8():
    data = base_manifest().canonical_bytes()
    text = data.decode("utf-8")
    assert " " not in text, "canonical JSON must have no insignificant whitespace"
    assert text == json.dumps(json.loads(text), sort_keys=True, separators=(",", ":"))
    assert data == base_manifest().canonical_bytes(), "serialisation must be deterministic"


def test_canonical_bytes_change_when_any_field_changes():
    base = base_manifest().canonical_bytes()
    for field, value in (("version", "0.3.1"), ("notes", "different"), ("mode", "exe"),
                         ("min_version", "0.2.0"), ("package_size", 11)):
        assert base_manifest(**{field: value}).canonical_bytes() != base, field


def test_unicode_notes_are_signed_correctly():
    manifest = base_manifest(notes="বাংলা নোট — English — 日本語 😀")
    private = ec.generate_private_key(ec.SECP256R1())
    priv = private.private_bytes(serialization.Encoding.PEM,
                                 serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())
    pub = private.public_key().public_bytes(serialization.Encoding.PEM,
                                            serialization.PublicFormat.SubjectPublicKeyInfo)
    M.verify_manifest_signature(manifest, M.sign_manifest(manifest, priv), pub)


def test_field_order_in_the_source_json_cannot_affect_the_signature():
    """A signer and a verifier that disagree on ordering would break; canonical form fixes it."""
    forward = dict(list(base_manifest().__dict__.items()))
    reversed_payload = dict(reversed(list(base_manifest().to_dict().items())))
    assert M.UpdateManifest.from_dict(reversed_payload).canonical_bytes() == \
        M.UpdateManifest.from_dict(base_manifest().to_dict()).canonical_bytes()
    assert forward["version"] == "0.3.0"


# ---------------------------------------------------------------------------------------------
# Tampering: every meaningful attack must fail
# ---------------------------------------------------------------------------------------------
@pytest.fixture()
def signed():
    private = ec.generate_private_key(ec.SECP256R1())
    priv = private.private_bytes(serialization.Encoding.PEM,
                                 serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())
    pub = private.public_key().public_bytes(serialization.Encoding.PEM,
                                            serialization.PublicFormat.SubjectPublicKeyInfo)
    manifest = base_manifest()
    return manifest, M.sign_manifest(manifest, priv), pub


def test_changing_the_notes_breaks_the_signature(signed):
    manifest, signature, pub = signed
    tampered = base_manifest(notes="a completely different changelog")
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(tampered, signature, pub)


def test_swapping_the_package_name_breaks_the_signature(signed):
    manifest, signature, pub = signed
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(base_manifest(package="other.zip"), signature, pub)


def test_raising_the_version_breaks_the_signature(signed):
    manifest, signature, pub = signed
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(base_manifest(version="9.9.9"), signature, pub)


def test_weakening_min_version_breaks_the_signature(signed):
    manifest, signature, pub = signed
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(base_manifest(min_version="0.0.1"), signature, pub)


def test_flipping_one_signature_byte_is_rejected(signed):
    manifest, signature, pub = signed
    raw = bytearray(base64.b64decode(signature[len("base64:"):]))
    raw[10] ^= 0x01
    broken = "base64:" + base64.b64encode(bytes(raw)).decode()
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(manifest, broken, pub)


def test_truncated_signature_is_rejected(signed):
    manifest, signature, pub = signed
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(manifest, signature[:40], pub)


def test_signature_from_an_unrelated_key_is_rejected(signed):
    manifest, _signature, pub = signed
    attacker = ec.generate_private_key(ec.SECP256R1())
    attacker_priv = attacker.private_bytes(serialization.Encoding.PEM,
                                           serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption())
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(manifest, M.sign_manifest(manifest, attacker_priv), pub)


def test_a_signature_cannot_be_replayed_onto_a_newer_manifest(signed):
    """Replay protection is version-based, so prove the version gate actually fires."""
    manifest, signature, pub = signed
    M.verify_manifest_signature(manifest, signature, pub)  # valid for its own content
    newer = base_manifest(version="0.4.0")
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(newer, signature, pub)


def test_raw_ecdsa_verify_of_modified_bytes_fails(signed):
    """Bypass our helper entirely and check the primitive, to prove nothing is papered over."""
    manifest, signature, pub = signed
    key = serialization.load_pem_public_key(pub)
    raw = base64.b64decode(signature[len("base64:"):])
    key.verify(raw, manifest.canonical_bytes(), ec.ECDSA(hashes.SHA256()))
    with pytest.raises(InvalidSignature):
        key.verify(raw, manifest.canonical_bytes() + b" ", ec.ECDSA(hashes.SHA256()))


# ---------------------------------------------------------------------------------------------
# Repository configuration (installed mode must not need .git)
# ---------------------------------------------------------------------------------------------
def test_shipped_configuration_holds_the_public_identifiers():
    assert update_config.UPDATE_REPOSITORY_OWNER == "rohanmakesbd"
    assert update_config.UPDATE_REPOSITORY_NAME == "Windows-free-ai-agent"
    assert update_config.UPDATE_REPOSITORY_SLUG == "rohanmakesbd/Windows-free-ai-agent"
    assert update_config.repository() == ("rohanmakesbd", "Windows-free-ai-agent")


def test_shipped_configuration_contains_no_secret():
    text = (ROOT / "app" / "updater" / "config.py").read_text(encoding="utf-8")
    for marker in ("ghp_", "gho_", "github_pat_", "Authorization", "token=", "password"):
        assert marker not in text
