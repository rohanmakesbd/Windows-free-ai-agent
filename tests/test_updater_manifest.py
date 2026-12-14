"""Manifest validation, compatibility gates, SHA-256 integrity, and signature authenticity."""
import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.updater import manifest as M


@pytest.fixture()
def keys():
    private = ec.generate_private_key(ec.SECP256R1())
    priv_pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())
    pub_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return priv_pem, pub_pem


@pytest.fixture()
def package(tmp_path):
    path = tmp_path / "ROHAN_DESKTOP_AI-0.2.0-windows-x64.zip"
    path.write_bytes(b"PK\x03\x04 pretend update payload")
    return path


def build_manifest(artifact: Path, **overrides):
    payload = {
        "schema": 1, "version": "0.2.0", "mode": "source",
        "package": artifact.name, "package_size": artifact.stat().st_size,
        "package_sha256": M.sha256_file(artifact), "notes": "Fixed things",
        "min_version": "0.1.0", "repository": "o/n", "tag": "v0.2.0", "files": {},
    }
    payload.update(overrides)
    return M.UpdateManifest.from_dict(payload)


def test_valid_manifest_round_trips(package):
    manifest = build_manifest(package)
    again = M.UpdateManifest.from_dict(manifest.to_dict())
    assert again.canonical_bytes() == manifest.canonical_bytes()


def test_canonical_bytes_are_stable_and_sorted(package):
    manifest = build_manifest(package)
    assert manifest.canonical_bytes() == json.dumps(
        manifest.to_dict(), sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize("field,value", [
    ("schema", 2), ("schema", "1"),
    ("version", "not-a-version"),
    ("mode", "macos"),
    ("package", "../evil.zip"),
    ("package", "C:\\evil.zip"),
    ("package_sha256", "abc"),
    ("package_size", 0), ("package_size", -5), ("package_size", "10"),
    ("min_version", "vNext"),
])
def test_manifest_rejects_bad_values(package, field, value):
    with pytest.raises(M.ManifestError):
        build_manifest(package, **{field: value})


@pytest.mark.parametrize("name", [
    "user-data/database/app.db", "database/app.db", "logs/app.log",
    "browser_profiles/x/Cookies", "voice_models/model.bin", ".env",
])
def test_manifest_refuses_to_claim_local_data(package, name):
    with pytest.raises(M.ManifestError, match="never touch local data"):
        build_manifest(package, files={name: "0" * 64})


def test_compatibility_accepts_a_newer_version_above_the_floor(package):
    build_manifest(package, min_version="0.1.0").check_compatibility("0.1.0")


def test_compatibility_rejects_a_version_below_the_floor(package):
    with pytest.raises(M.ManifestError, match="requires version"):
        build_manifest(package, min_version="0.5.0").check_compatibility("0.1.0")


def test_compatibility_rejects_a_downgrade(package):
    with pytest.raises(M.ManifestError, match="not newer"):
        build_manifest(package, version="0.1.0").check_compatibility("0.1.0")


def test_package_size_mismatch_is_caught(package):
    manifest = build_manifest(package, package_size=package.stat().st_size + 1)
    with pytest.raises(M.ManifestError, match="size mismatch"):
        manifest.verify_package(package)


def test_package_digest_mismatch_is_caught(package):
    manifest = build_manifest(package, package_sha256="a" * 64)
    with pytest.raises(M.ManifestError, match="SHA-256 mismatch"):
        manifest.verify_package(package)


def test_missing_package_is_caught(tmp_path, package):
    manifest = build_manifest(package)
    with pytest.raises(M.ManifestError, match="missing"):
        manifest.verify_package(tmp_path / "gone.zip")


def test_signature_round_trip_verifies(package):
    manifest = build_manifest(package)
    signature = M.sign_manifest(manifest, KEYS[0])
    M.verify_manifest_signature(manifest, signature, KEYS[1])


def test_a_single_byte_change_breaks_the_signature(package):
    manifest = build_manifest(package)
    signature = M.sign_manifest(manifest, KEYS[0])
    tampered = build_manifest(package, notes="evil new notes about a totally different release")
    with pytest.raises(M.SignatureError, match="not signed"):
        M.verify_manifest_signature(tampered, signature, KEYS[1])


def test_a_different_key_cannot_verify(package):
    manifest = build_manifest(package)
    other = ec.generate_private_key(ec.SECP256R1())
    other_priv = other.private_bytes(serialization.Encoding.PEM,
                                     serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption())
    signature = M.sign_manifest(manifest, other_priv)
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(manifest, signature, KEYS[1])


@pytest.mark.parametrize("bad", ["", "   ", "not-base64!!!", "base64:@@@@"])
def test_malformed_signatures_are_rejected(package, bad):
    manifest = build_manifest(package)
    with pytest.raises(M.SignatureError):
        M.verify_manifest_signature(manifest, bad, KEYS[1])


def test_missing_public_key_blocks_installation(package):
    manifest = build_manifest(package)
    signature = M.sign_manifest(manifest, KEYS[0])
    with pytest.raises(M.SignatureError, match="No update signing public key"):
        M.verify_manifest_signature(manifest, signature, None)


def test_verify_update_requires_a_signature_by_default(package):
    manifest = build_manifest(package)
    with pytest.raises(M.SignatureError):
        M.verify_update(manifest, package, "", KEYS[1], allow_unsigned=False)


def test_unsigned_mode_still_requires_a_matching_digest(package):
    manifest = build_manifest(package)
    outcome = M.verify_update(manifest, package, "", KEYS[1], allow_unsigned=True)
    assert outcome.verified_signature is False
    assert outcome.verified_digest is True
    assert outcome.warnings
    tampered = build_manifest(package, package_sha256="b" * 64)
    with pytest.raises(M.ManifestError):
        M.verify_update(tampered, package, "", KEYS[1], allow_unsigned=True)


def test_signed_update_reports_full_verification(package):
    manifest = build_manifest(package)
    signature = M.sign_manifest(manifest, KEYS[0])
    outcome = M.verify_update(manifest, package, signature, KEYS[1])
    assert outcome.verified_signature and outcome.verified_digest
    assert outcome.describe().startswith("Signature verified")


def test_bundled_public_key_exists_and_is_a_valid_ec_key():
    key_pem = M.load_public_key_pem()
    assert key_pem, "the app must ship a public key or signed updates cannot work"
    key = serialization.load_pem_public_key(key_pem)
    assert isinstance(key, ec.EllipticCurvePublicKey)


def test_bundled_public_key_is_not_a_private_key():
    text = M.load_public_key_pem().decode()
    assert "PRIVATE KEY" not in text
    assert text.startswith("-----BEGIN PUBLIC KEY-----")


def test_signature_helpers_are_base64_prefixed(package):
    manifest = build_manifest(package)
    signature = M.sign_manifest(manifest, KEYS[0])
    assert signature.startswith("base64:")
    base64.b64decode(signature[7:], validate=True)


KEYS = (None, None)


@pytest.fixture(autouse=True)
def _install_keys(keys):
    global KEYS
    KEYS = keys
    yield
    KEYS = (None, None)
