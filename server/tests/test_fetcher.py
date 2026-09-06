from unittest.mock import MagicMock, patch

from inkflow.services.pipeline.fetch import BlogFetcher, GithubFetcher, TwitterFetcher, get_fetcher


def test_blog_fetcher_manual_override():
    fetcher = BlogFetcher()
    result = fetcher.fetch("https://example.com", source_text_override="manual text")
    assert result.fetch_status == "fetched"
    assert result.raw_text == "manual text"
    assert result.metadata["fetcher"] == "blog_manual"


def test_blog_fetcher_direct_success():
    fetcher = BlogFetcher()
    with patch("inkflow.services.pipeline.fetch.httpx.Client") as mock_client:
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.text = "<html><body><article><p>direct content</p></article></body></html>"
        mock_client.return_value.__enter__.return_value.get.return_value = resp
        result = fetcher.fetch("https://example.com/article")
    assert result.fetch_status == "fetched"
    assert "direct content" in result.raw_text
    assert result.metadata["method"] == "direct"


def test_blog_fetcher_medium_json_fallback():
    fetcher = BlogFetcher()
    responses = []

    def fake_get(url, **kwargs):
        resp = MagicMock()
        if "?format=json" in url:
            resp.raise_for_status = MagicMock()
            resp.text = "])}while(1);</x>" + '{"payload":{"value":{"title":"Medium Title","content":{"bodyModel":{"paragraphs":[{"text":"para one"},{"text":"para two"},{"type":4}]}}}}}'
        else:
            resp.raise_for_status = MagicMock(side_effect=Exception("403 Forbidden"))
            resp.text = ""
        responses.append(url)
        return resp

    with patch("inkflow.services.pipeline.fetch.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.side_effect = fake_get
        result = fetcher.fetch("https://medium.com/@user/how-kafka-works-123")
    assert result.fetch_status == "fetched"
    assert result.metadata["method"] == "medium_json"
    assert "Medium Title" in result.raw_text
    assert "para one" in result.raw_text


def test_blog_fetcher_reader_fallback():
    fetcher = BlogFetcher()
    reader_url = "https://r.jina.ai/https://blocked.example/article"

    def fake_get(url, **kwargs):
        resp = MagicMock()
        if url == reader_url:
            resp.raise_for_status = MagicMock()
            resp.text = "# Reader Markdown\n\nclean content"
        else:
            resp.raise_for_status = MagicMock(side_effect=Exception("403 Forbidden"))
            resp.text = ""
        return resp

    with patch("inkflow.services.pipeline.fetch.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.side_effect = fake_get
        result = fetcher.fetch("https://blocked.example/article")
    assert result.fetch_status == "fetched"
    assert result.metadata["method"] == "reader"
    assert "clean content" in result.raw_text


def test_blog_fetcher_wayback_fallback():
    fetcher = BlogFetcher()

    def fake_get(url, **kwargs):
        resp = MagicMock()
        if url.startswith("https://archive.org/wayback/available"):
            resp.raise_for_status = MagicMock()
            resp.json = MagicMock(return_value={"archived_snapshots": {"closest": {"available": True, "url": "https://web.archive.org/web/2020id_/https://gone.example/post"}}})
        elif "web.archive.org" in url:
            resp.raise_for_status = MagicMock()
            resp.text = "<html><body><article><p>archived content</p></article></body></html>"
        else:
            resp.raise_for_status = MagicMock(side_effect=Exception("403 Forbidden"))
            resp.text = ""
        return resp

    with patch("inkflow.services.pipeline.fetch.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.side_effect = fake_get
        result = fetcher.fetch("https://gone.example/post")
    assert result.fetch_status == "fetched"
    assert result.metadata["method"] == "wayback"
    assert "archived content" in result.raw_text


def test_blog_fetcher_all_fallback_fail_manual_required():
    fetcher = BlogFetcher()

    def fake_get(url, **kwargs):
        resp = MagicMock()
        resp.raise_for_status = MagicMock(side_effect=Exception("403 Forbidden"))
        resp.text = ""
        return resp

    with patch("inkflow.services.pipeline.fetch.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.side_effect = fake_get
        result = fetcher.fetch("https://blocked.example/article")
    assert result.fetch_status == "manual_required"
    assert "手动粘贴正文" in result.error_message


def test_twitter_fetcher_no_override():
    fetcher = TwitterFetcher()
    result = fetcher.fetch("https://twitter.com/user/status/123")
    assert result.fetch_status == "manual_required"
    assert "手动" in result.error_message


def test_twitter_fetcher_with_override():
    fetcher = TwitterFetcher()
    result = fetcher.fetch(
        "https://twitter.com/user/status/123",
        source_text_override="This is a tweet",
    )
    assert result.fetch_status == "fetched"
    assert result.raw_text == "This is a tweet"


def test_fetcher_factory():
    f = get_fetcher("https://github.com/owner/repo")
    assert isinstance(f, GithubFetcher)
    f = get_fetcher("https://twitter.com/user/status/1")
    assert isinstance(f, TwitterFetcher)
    f = get_fetcher("https://example.com/article")
    assert isinstance(f, BlogFetcher)


def test_fetcher_selection_by_url_type():
    # v2 起 fetcher 不再暴露 match()，选型统一走 get_fetcher（内部按来源类型判断）
    assert isinstance(get_fetcher("https://github.com/owner/repo"), GithubFetcher)
    assert isinstance(get_fetcher("https://example.com"), BlogFetcher)
    assert not isinstance(get_fetcher("https://example.com"), GithubFetcher)
