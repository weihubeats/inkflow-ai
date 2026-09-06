from pathlib import Path
from unittest.mock import patch

from inkflow.core.config import settings
from inkflow.models import Source
from inkflow.services.pipeline.images import extract_image_urls, download_images
from inkflow.services.pipeline.parse import parse_source


def test_extract_image_urls_from_html():
    html = '<html><body><img src="/img/a.png"><img src="https://cdn.example.com/x.webp"><p>text</p></body></html>'
    urls = extract_image_urls(html, "https://example.com/post")
    assert "https://example.com/img/a.png" in urls
    assert "https://cdn.example.com/x.webp" in urls


def test_extract_image_urls_from_markdown():
    md = "![图](https://cdn.example.com/a.png)\n\n![second](https://cdn.example.com/b.jpg)"
    urls = extract_image_urls(md)
    assert urls == ["https://cdn.example.com/a.png", "https://cdn.example.com/b.jpg"]


def test_extract_image_urls_skips_data_uri():
    src = '<img src="data:image/png;base64,AAAA"><img src="https://ok.example.com/i.png">'
    urls = extract_image_urls(src, "https://example.com/")
    assert urls == ["https://ok.example.com/i.png"]


def test_parser_blog_extracts_absolute_images():
    source = Source(
        url="https://example.com/article",
        url_hash="abc",
        source_type="blog",
        raw_html='<html><head><title>Test</title></head><body>'
                '<p>Hello</p><img src="/img/a.jpg"><img src="https://cdn.example.com/b.png">'
                '<article><p>content</p></article></body></html>',
        raw_text="Hello content.",
    )
    result = parse_source(source)
    assert "https://example.com/img/a.jpg" in result.images
    assert "https://cdn.example.com/b.png" in result.images


def test_download_images_skips_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MAX_IMAGES_PER_ARTICLE", 5)

    def fake_client(*a, **k):
        class R:
            headers = {"content-type": "image/png"}
            content = b"\x89PNG\r\n\x1a\n" + b"0" * 64

            def raise_for_status(self):
                pass

        class Ctx:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get(self, url):
                if url.endswith("broken.png"):
                    raise RuntimeError("boom")
                return R()

        return Ctx()

    import inkflow.services.pipeline.images as ims
    monkeypatch.setattr(ims.httpx, "Client", fake_client)

    out = download_images(["https://cdn.example.com/ok.png", "https://cdn.example.com/broken.png"], tmp_path)
    assert len(out) == 1
    assert out[0]["web_path"].startswith("/images/")
    assert Path(out[0]["file_path"]).exists()


def test_download_svg_keeps_svg_extension(tmp_path, monkeypatch):
    from pathlib import Path

    import inkflow.services.pipeline.images as ims

    def fake_client(*a, **k):
        class R:
            headers = {"content-type": "image/svg+xml"}
            content = b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"

            def raise_for_status(self):
                pass

        class Ctx:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get(self, url):
                return R()

        return Ctx()

    monkeypatch.setattr(ims.httpx, "Client", fake_client)

    out = download_images(["https://img.shields.io/github/stars/org/repo"], tmp_path)
    assert len(out) == 1
    name = Path(out[0]["file_path"]).name
    assert name.endswith(".svg"), name
    assert out[0]["web_path"].endswith(name)
    assert (tmp_path / name).read_bytes().startswith(b"<svg")