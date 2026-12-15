"""Semantic version ordering and the "is this an update" decision."""
import pytest

from app import version as V


@pytest.mark.parametrize("text,expected", [
    ("1.2.3", "1.2.3"),
    ("v1.2.3", "1.2.3"),
    ("V0.1.0", "0.1.0"),
    ("1.0.0-rc.1", "1.0.0-rc.1"),
    ("1.0.0+build.9", "1.0.0"),
])
def test_parse_accepts_semver_with_optional_prefix(text, expected):
    assert str(V.parse(text)) == expected


@pytest.mark.parametrize("text", ["", "1.2", "1.2.3.4", "latest", "v", "1.2.x", None, "  "])
def test_parse_rejects_non_semver(text):
    with pytest.raises(ValueError):
        V.parse(text)


def test_prerelease_ordering_follows_semver():
    assert V.parse("1.0.0-alpha") < V.parse("1.0.0-beta")
    assert V.parse("1.0.0-beta") < V.parse("1.0.0-rc.1")
    assert V.parse("1.0.0-rc.1") < V.parse("1.0.0-rc.2")
    assert V.parse("1.0.0-rc.2") < V.parse("1.0.0")


def test_patch_beats_prerelease_of_same_series():
    assert V.parse("0.1.1") > V.parse("0.1.0")
    assert V.parse("1.0.0") > V.parse("0.9.9")


def test_build_metadata_is_ignored_for_ordering():
    assert V.parse("1.0.0+abc") == V.parse("1.0.0+xyz")
    assert not (V.parse("1.0.0+abc") > V.parse("1.0.0"))


def test_is_newer_uses_the_running_version_by_default():
    # Derive candidates from the running version rather than hard-coding a literal, so this
    # test does not silently start asserting the wrong thing on every version bump.
    running = V.current()
    newer = f"{running.major}.{running.minor}.{running.patch + 1}"
    older = f"{running.major}.{running.minor}.{max(running.patch - 1, 0)}"
    assert V.is_newer(newer) is True
    assert V.is_newer(V.APP_VERSION) is False
    assert V.is_newer(older) is False


def test_unparseable_candidate_is_never_an_update():
    assert V.is_newer("definitely-not-a-version") is False
    assert V.is_newer("") is False


def test_app_version_is_itself_valid_semver():
    assert V.parse(V.APP_VERSION) == V.current()


def test_tag_normalisation_strips_only_leading_v():
    assert V.normalise_tag("v1.2.3") == "1.2.3"
    assert V.normalise_tag("1.2.3") == "1.2.3"
    assert V.normalise_tag(" v2.0.0 ") == "2.0.0"
