from inkflow.services.pipeline.urls import normalize_url, detect_source_type, is_safe_url, url_hash, parse_github_url


def test_normalize_url():
    assert normalize_url("example.com/path") == "https://example.com/path"
    assert normalize_url("https://example.com/path") == "https://example.com/path"
    assert normalize_url("  https://example.com/path  ") == "https://example.com/path"


def test_normalize_removes_fragment():
    url = normalize_url("https://example.com/page#section")
    assert "#" not in url


def test_detect_source_type():
    assert detect_source_type("https://twitter.com/abc/status/123") == "twitter"
    assert detect_source_type("https://x.com/abc/status/123") == "twitter"
    assert detect_source_type("https://github.com/owner/repo") == "github"
    assert detect_source_type("https://example.com/article") == "blog"


def test_is_safe_url():
    assert is_safe_url("https://example.com") is True
    assert is_safe_url("http://example.com") is True
    assert is_safe_url("file:///etc/passwd") is False
    assert is_safe_url("ftp://example.com") is False
    assert is_safe_url("javascript:alert(1)") is False
    assert is_safe_url("http://localhost") is False
    assert is_safe_url("http://127.0.0.1") is False
    assert is_safe_url("http://0.0.0.0") is False
    assert is_safe_url("http://10.0.0.1") is False
    assert is_safe_url("http://172.16.0.1") is False
    assert is_safe_url("http://192.168.1.1") is False
    assert is_safe_url("http://169.254.0.1") is False


def test_url_hash():
    h1 = url_hash("https://example.com/path")
    h2 = url_hash("https://example.com/path")
    assert h1 == h2
    h3 = url_hash("https://example.com/other")
    assert h1 != h3


def test_parse_github_url():
    r = parse_github_url("https://github.com/owner/repo")
    assert r["url_type"] == "repo"
    assert r["owner"] == "owner"
    assert r["repo"] == "repo"

    r = parse_github_url("https://github.com/owner/repo/issues/42")
    assert r["url_type"] == "issue"
    assert r["issue_number"] == "42"

    r = parse_github_url("https://github.com/owner/repo/releases/tag/v1.0")
    assert r["url_type"] == "release"
    assert r["release_tag"] == "v1.0"
