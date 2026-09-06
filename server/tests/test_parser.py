from inkflow.models import Source
from inkflow.services.pipeline.parse import parse_source, ParserError


def test_parse_blog_no_html():
    source = Source(url="https://example.com", url_hash="abc", source_type="blog")
    try:
        parse_source(source)
        assert False, "Should have raised"
    except ParserError:
        pass


def test_parse_blog_from_text_without_html():
    source = Source(
        url="https://example.com/article",
        url_hash="abc",
        source_type="blog",
        raw_text="# 标题来了\n\n![图1](https://cdn.example.com/a.png)\n\n正文内容。\n\n```python\nprint(123)\n```",
    )
    result = parse_source(source)
    assert result.title == "标题来了"
    assert "https://cdn.example.com/a.png" in result.images
    assert any("print(123)" in c for c in result.code_blocks)


def test_parse_github():
    source = Source(
        url="https://github.com/owner/repo",
        url_hash="abc",
        source_type="github",
        raw_text="# Repo Title\n\nDescription here.",
        metadata_json={"github_url_type": "repo", "owner": "owner", "repo": "repo"},
    )
    result = parse_source(source)
    assert result.title == "owner/repo"
    assert "Repo Title" in result.plain_text


def test_parse_github_issue():
    source = Source(
        url="https://github.com/owner/repo/issues/1",
        url_hash="abc",
        source_type="github",
        raw_text="# Bug Report\n\nSome bug description.",
        metadata_json={
            "github_url_type": "issue",
            "issue_title": "Bug Report",
            "issue_body": "Some bug description.",
        },
    )
    result = parse_source(source)
    assert result.title == "Bug Report"
    assert "bug" in result.plain_text.lower()


def test_parse_github_filters_decorative_images():
    source = Source(
        url="https://github.com/owner/repo",
        url_hash="abc",
        source_type="github",
        raw_text=(
            "# Repo\n\n"
            "![badge](https://img.shields.io/badge/build-passing-brightgreen)\n"
            "![stars](https://img.shields.io/github/stars/owner/repo)\n"
            "![logo](https://avatars.githubusercontent.com/u/12345?v=4)\n"
            "![preview](https://opengraph.githubassets.com/xxx/owner/repo)\n"
            "![docs](https://raw.githubusercontent.com/owner/repo/main/docs/logo.png)\n"
            "![arch](https://raw.githubusercontent.com/owner/repo/main/docs/architecture.png)\n"
            "![screenshot](https://private-user-images.githubusercontent.com/1234/5678.png)\n"
            "![](https://github.githubassets.com/images/icons/emoji/octocat.png)\n"
        ),
        metadata_json={"github_url_type": "repo", "owner": "owner", "repo": "repo"},
    )
    result = parse_source(source)
    assert "img.shields.io" not in " ".join(result.images)
    assert "avatars.githubusercontent" not in " ".join(result.images)
    assert "opengraph.githubassets" not in " ".join(result.images)
    assert "logo.png" not in " ".join(result.images)
    assert "githubassets.com" not in " ".join(result.images)
    assert result.images == [
        "https://raw.githubusercontent.com/owner/repo/main/docs/architecture.png",
        "https://private-user-images.githubusercontent.com/1234/5678.png",
    ]


def test_parse_github_filters_by_alt_text():
    source = Source(
        url="https://github.com/owner/repo",
        url_hash="abc",
        source_type="github",
        raw_text=(
            "# Repo\n\n"
            "![Project Logo](https://raw.githubusercontent.com/owner/repo/main/logo.svg)\n"
            "![徽章](https://raw.githubusercontent.com/owner/repo/main/badge.svg)\n"
            "![系统架构图](https://raw.githubusercontent.com/owner/repo/main/diagram.png)\n"
        ),
        metadata_json={"github_url_type": "repo", "owner": "owner", "repo": "repo"},
    )
    result = parse_source(source)
    assert result.images == ["https://raw.githubusercontent.com/owner/repo/main/diagram.png"]


def test_parse_github_filters_html_images():
    source = Source(
        url="https://github.com/owner/repo",
        url_hash="abc",
        source_type="github",
        raw_html=(
            "<html><body>"
            '<img src="https://img.shields.io/github/license/owner/repo">'
            '<img src="https://raw.githubusercontent.com/owner/repo/main/docs/flow.png">'
            "</body></html>"
        ),
        metadata_json={"github_url_type": "repo", "owner": "owner", "repo": "repo"},
    )
    result = parse_source(source)
    assert result.images == ["https://raw.githubusercontent.com/owner/repo/main/docs/flow.png"]


def test_parse_twitter():
    source = Source(
        url="https://twitter.com/user/status/1",
        url_hash="abc",
        source_type="twitter",
        raw_text="This is a tweet about something important.\n\nAnother line.",
    )
    result = parse_source(source)
    assert "This is a tweet" in result.title
    assert "tweet" in result.plain_text
