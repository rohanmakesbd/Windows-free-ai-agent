"""GitHub release client: filtering, caching, conditional requests, rate limits, degradation."""
import httpx
import pytest

from app.updater.github import (
    GitHubReleaseClient,
    ReleaseInfo,
    UpdateCache,
    detect_repository,
    normalise_repo_slug,
    select_assets,
)


def make_release(tag="v0.2.0", prerelease=False, draft=False, assets=None):
    return {
        "tag_name": tag,
        "name": f"Release {tag}",
        "body": "Notes here",
        "draft": draft,
        "prerelease": prerelease,
        "published_at": "2026-01-02T03:04:05Z",
        "html_url": f"https://github.com/o/n/releases/tag/{tag}",
        "assets": assets or [],
    }


def asset(name, size=100):
    return {"name": name, "size": size,
            "browser_download_url": f"https://github.com/o/n/releases/download/v0.2.0/{name}",
            "content_type": "application/octet-stream", "digest": ""}


def client_for(handler, cache=None, min_interval=0):
    transport = httpx.MockTransport(handler)
    return GitHubReleaseClient(
        repo=("o", "n"), cache=cache, min_interval_seconds=min_interval,
        client=httpx.Client(transport=transport))


def test_repository_detected_from_the_live_git_remote():
    assert detect_repository() == ("rohanmakesbd", "Windows-free-ai-agent")


@pytest.mark.parametrize("text,expected", [
    ("o/n", ("o", "n")),
    ("https://github.com/o/n", ("o", "n")),
    ("https://github.com/o/n.git", ("o", "n")),
    ("git@github.com:o/n.git", ("o", "n")),
    ("https://github.com/o/n/", ("o", "n")),
])
def test_repo_slug_accepts_every_remote_form(text, expected):
    assert normalise_repo_slug(text) == expected


@pytest.mark.parametrize("text", ["", "onlyone", "https://github.com/", "o/n/../x"])
def test_repo_slug_rejects_garbage(text):
    with pytest.raises(ValueError):
        normalise_repo_slug(text)


def test_newer_stable_release_is_an_update():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=make_release())

    result = client_for(handler).check()
    assert result.status == "update"
    assert result.has_update
    assert str(result.latest.version) == "0.2.0"
    assert result.latest.notes == "Notes here"
    assert len(calls) == 1


def test_same_version_is_current():
    def handler(request):
        return httpx.Response(200, json=make_release(tag="v0.1.0"))
    result = client_for(handler).check()
    assert result.status == "current"
    assert not result.has_update


def test_older_release_never_reports_an_update():
    def handler(request):
        return httpx.Response(200, json=make_release(tag="v0.0.9"))
    assert client_for(handler).check().status == "current"


def test_draft_release_is_ignored():
    def handler(request):
        return httpx.Response(200, json=make_release(draft=True))
    result = client_for(handler).check()
    assert result.status == "no_release"


def test_prerelease_is_ignored_even_when_newer():
    def handler(request):
        return httpx.Response(200, json=make_release(tag="v9.9.9-rc.1", prerelease=True))
    result = client_for(handler).check()
    assert result.status == "no_release"
    assert not result.has_update


def test_missing_release_is_reported_not_raised():
    def handler(request):
        return httpx.Response(404, json={"message": "Not Found"})
    assert client_for(handler).check().status == "no_release"


def test_etag_is_stored_and_replayed():
    seen = {}

    def handler(request):
        if "If-None-Match" in request.headers:
            seen["conditional"] = True
            return httpx.Response(304, headers={"ETag": '"abc"'})
        return httpx.Response(200, json=make_release(), headers={"ETag": '"abc"'})

    cache_dir = __import__("pathlib").Path(__import__("tempfile").mkdtemp())
    cache = UpdateCache(cache_dir / "c.json")
    first = client_for(handler, cache=cache, min_interval=0).check()
    assert first.status == "update"
    assert cache.get("etag") == '"abc"'
    second = client_for(handler, cache=cache, min_interval=0).check()
    assert seen.get("conditional") is True
    assert second.from_cache is True
    assert second.status == "update"


def test_min_interval_short_circuits_without_a_request():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=make_release())

    cache_dir = __import__("pathlib").Path(__import__("tempfile").mkdtemp())
    cache = UpdateCache(cache_dir / "c.json")
    client_for(handler, cache=cache, min_interval=0).check()
    before = len(requests)
    client_for(handler, cache=cache, min_interval=3600).check()
    assert len(requests) == before, "a throttled check must not hit the network"


def test_rate_limit_is_reported_and_the_app_is_unaffected():
    def handler(request):
        return httpx.Response(403, headers={"X-RateLimit-Remaining": "0",
                                            "X-RateLimit-Reset": "9999999999"},
                              json={"message": "API rate limit exceeded"})
    result = client_for(handler).check()
    assert result.status == "rate_limited"
    assert "rate limit" in result.summary().lower()


def test_network_failure_degrades_to_offline():
    def handler(request):
        raise httpx.ConnectError("no network")

    result = client_for(handler).check()
    assert result.status == "offline"
    assert "offline" in result.summary().lower() or "network" in result.summary().lower()


def test_server_error_does_not_raise():
    def handler(request):
        return httpx.Response(500, json={"message": "boom"})
    result = client_for(handler).check()
    assert result.status == "error"
    assert not result.has_update


def test_cached_update_is_still_offered_when_the_network_dies():
    cache_dir = __import__("pathlib").Path(__import__("tempfile").mkdtemp())
    cache = UpdateCache(cache_dir / "c.json")

    def good(request):
        return httpx.Response(200, json=make_release())

    client_for(good, cache=cache, min_interval=0).check()

    def dead(request):
        raise httpx.ConnectError("no network")

    result = client_for(dead, cache=cache, min_interval=0).check()
    assert result.has_update, "a saved result must survive an offline check"
    assert result.from_cache


def test_non_semver_tag_is_an_error_not_a_crash():
    def handler(request):
        return httpx.Response(200, json=make_release(tag="release-latest"))
    assert client_for(handler).check().status == "error"


def test_assets_with_non_https_urls_are_dropped():
    payload = make_release(assets=[
        {"name": "a.zip", "size": 1, "browser_download_url": "http://insecure/a.zip"},
        {"name": "b.zip", "size": 1, "browser_download_url": "https://ok/b.zip"},
    ])

    def handler(request):
        return httpx.Response(200, json=payload)

    release = client_for(handler).check().latest
    assert [a.name for a in release.assets] == ["b.zip"]


def test_select_assets_classifies_each_release_file():
    payload = make_release(assets=[
        asset("ROHAN_DESKTOP_AI-0.2.0-windows-x64.zip"),
        asset("update-manifest.json"),
        asset("update-manifest.sig"),
        asset("ROHAN_DESKTOP_AI-0.2.0-windows-x64.zip.sha256"),
        asset("RELEASE_NOTES.md"),
    ])

    def handler(request):
        return httpx.Response(200, json=payload)

    chosen = select_assets(client_for(handler).check().latest)
    assert chosen["package"].name.endswith("windows-x64.zip")
    assert chosen["manifest"].name == "update-manifest.json"
    assert chosen["signature"].name == "update-manifest.sig"
    assert chosen["checksum"].name.endswith(".sha256")
    assert chosen["notes"].name == "RELEASE_NOTES.md"


def test_release_info_is_newer_property():
    release = ReleaseInfo("v0.2.0", __import__("app.version", fromlist=["parse"]).parse("0.2.0"),
                          "n", "", "", "https://x")
    assert release.is_newer_than_current is True
