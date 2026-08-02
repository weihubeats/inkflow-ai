from app.models import Source
from app.services.parser import parse_source, ParserError


def test_parse_blog_no_html():
    source = Source(url="https://example.com", url_hash="abc", source_type="blog")
    try:
        parse_source(source)
        assert False, "Should have raised"
    except ParserError:
        pass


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
