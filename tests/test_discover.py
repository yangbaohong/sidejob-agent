"""discover.py のテスト（ネットワーク不要）。"""

from src.discover import extract_job_urls, filter_new, load_seen, save_seen

HTML = """
<a href="/public/jobs/13644347">Python 案件</a>
<a href="https://crowdworks.jp/public/jobs/13644331?ref=list">React 案件</a>
<a href="/public/jobs/13644347">重複リンク</a>
<a href="/public/employees/6658651">案件ではない</a>
"""


def test_extract_job_urls_dedupes_and_keeps_order():
    assert extract_job_urls(HTML) == [
        "https://crowdworks.jp/public/jobs/13644347",
        "https://crowdworks.jp/public/jobs/13644331",
    ]


def test_extract_job_urls_empty():
    assert extract_job_urls("<p>案件なし</p>") == []


def test_filter_new():
    urls = ["https://crowdworks.jp/public/jobs/1", "https://crowdworks.jp/public/jobs/2"]
    assert filter_new(urls, {"https://crowdworks.jp/public/jobs/1"}) == [urls[1]]


def test_seen_roundtrip(tmp_path):
    path = tmp_path / "seen_jobs.json"
    assert load_seen(path) == set()
    save_seen({"https://crowdworks.jp/public/jobs/1"}, path)
    assert load_seen(path) == {"https://crowdworks.jp/public/jobs/1"}


VUE_HTML = (
    '<div id="vue-container" data="{&quot;searchResult&quot;:{&quot;job_offers&quot;:['
    '{&quot;job_offer&quot;:{&quot;id&quot;:13669915,&quot;title&quot;:&quot;A&quot;}},'
    '{&quot;job_offer&quot;:{&quot;id&quot;:13669012,&quot;title&quot;:&quot;B&quot;}}'
    ']}}"></div>'
)


def test_extract_job_urls_from_vue_data():
    assert extract_job_urls(VUE_HTML) == [
        "https://crowdworks.jp/public/jobs/13669915",
        "https://crowdworks.jp/public/jobs/13669012",
    ]
