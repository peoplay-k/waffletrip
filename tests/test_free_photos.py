"""자유 이용 인물 사진 — 별칭 일치와 공용 분류 대체(2026-12-21)."""
from tools import free_photos as fp


class _Resp:
    def __init__(self, data):
        self._d = data

    def json(self):
        return self._d


def _entity(qid, desc, p18=None, p373=None, kind="Q5"):
    claims = {"P31": [{"mainsnak": {"datavalue": {"value": {"id": kind}}}}]}
    if p18:
        claims["P18"] = [{"mainsnak": {"datavalue": {"value": p18}}}]
    if p373:
        claims["P373"] = [{"mainsnak": {"datavalue": {"value": p373}}}]
    return {"descriptions": {"ko": {"value": desc}}, "claims": claims}


def _info(name, lic):
    return {"query": {"pages": {"1": {"imageinfo": [{
        "thumburl": f"https://upload.wikimedia.org/thumb/{name}?x=1",
        "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{name}",
        "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": "<a>Kim</a>"}}}]}}}}


class FakeClient:
    def __init__(self, search, entities, members=(), licenses=None):
        self.search, self.entities = search, entities
        self.members, self.licenses = list(members), licenses or {}
        self.calls = []

    def get(self, url, params=None):
        p = params or {}
        self.calls.append(p.get("action") + ":" + (p.get("list") or p.get("prop") or ""))
        if p.get("action") == "wbsearchentities":
            return _Resp({"search": self.search})
        if p.get("action") == "wbgetentities":
            return _Resp({"entities": self.entities})
        if p.get("list") == "categorymembers":
            return _Resp({"query": {"categorymembers": [{"title": "File:" + m} for m in self.members]}})
        name = p["titles"].removeprefix("File:")
        return _Resp(_info(name, self.licenses.get(name, "CC BY-SA 4.0")))


def test_p18_still_first():
    c = FakeClient([{"id": "Q1", "label": "로이킴"}], {"Q1": _entity("Q1", "가수", p18="Roy.jpg", p373="Roy Kim")},
                   members=["Other.jpg"])
    p = fp.photo_for(c, "로이킴")
    assert p["file"] == "Roy.jpg"
    assert p["url"] == "https://upload.wikimedia.org/thumb/Roy.jpg"


def test_category_used_when_no_p18():
    c = FakeClient([{"id": "Q2", "label": "송혜교"}], {"Q2": _entity("Q2", "배우", p373="Song Hye-kyo")},
                   members=["Cover.svg", "Lilac_logo.png", "Album cover.jpg", "Song 2024.jpg"])
    p = fp.photo_for(c, "송혜교")
    assert p["file"] == "Song 2024.jpg"          # 사진 파일만 — svg 는 건너뛴다
    assert "위키미디어 공용" in fp.markdown_line(p) and "CC BY-SA 4.0" in fp.markdown_line(p)


def test_non_free_category_files_skipped():
    c = FakeClient([{"id": "Q2", "label": "송혜교"}], {"Q2": _entity("Q2", "배우", p373="Song")},
                   members=["A.jpg", "B.jpg"], licenses={"A.jpg": "Fair use"})
    assert fp.photo_for(c, "송혜교")["file"] == "B.jpg"


def test_logo_p18_skipped_for_category_photo():
    c = FakeClient([{"id": "Q5", "label": "아이유"}], {"Q5": _entity("Q5", "가수", p18="Lilac_logo.png", p373="IU")},
                   members=["IU 2025.jpg"])
    assert fp.photo_for(c, "아이유")["file"] == "IU 2025.jpg"


def test_alias_match_accepted_partial_rejected():
    ent = {"Q3": _entity("Q3", "보이 밴드", p18="BTS.jpg", kind="Q5741069")}
    alias = FakeClient([{"id": "Q3", "label": "방탄소년단", "match": {"type": "alias", "text": "BTS"}}], ent)
    assert fp.photo_for(alias, "BTS")["label"] == "BTS"
    partial = FakeClient([{"id": "Q3", "label": "방탄소년단", "match": {"type": "label", "text": "방탄소년단"}}], ent)
    assert fp.photo_for(partial, "방탄") is None


def test_non_entertainer_rejected_even_with_category():
    c = FakeClient([{"id": "Q4", "label": "김광규"}], {"Q4": _entity("Q4", "시인", p373="Kim Kwang-kyu")},
                   members=["Poet.jpg"])
    assert fp.photo_for(c, "김광규") is None


# ── 스타 본인 인스타그램 게시물 퍼가기(2026-12-21) ──
from src.render.md import render  # noqa: E402


def test_instagram_post_and_reel_embed():
    h = render("첫 문단.\n\n@instagram https://www.instagram.com/p/C1a2B3c4D5e/\n\n끝.")
    assert '<iframe src="https://www.instagram.com/p/C1a2B3c4D5e/embed/"' in h
    h2 = render("@instagram https://instagram.com/reel/AbC_d-12345?igsh=xyz")
    assert 'src="https://www.instagram.com/reel/AbC_d-12345/embed/"' in h2


def test_instagram_rejects_other_urls():
    for bad in ("@instagram https://www.instagram.com/someaccount/",
                "@instagram https://evil.example/p/C1a2B3c4D5e/",
                "@instagram javascript:alert(1)",
                '@instagram https://www.instagram.com/p/abc"onload=x/'):
        h = render(bad)
        assert "iframe" not in h and "@instagram" not in h and "onload" not in h
