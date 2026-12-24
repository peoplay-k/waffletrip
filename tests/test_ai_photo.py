import os

from PIL import Image

from tools import ai_photo
from src.render import ai_images


def test_attach_sets_frontmatter_and_bakes(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_photo, "OUT_DIR", str(tmp_path / "ai"))
    md = tmp_path / "20261220_korea_x.md"
    md.write_text("---\nid: a\ntitle: t\nstatus: approved\n---\n\n본문\n", encoding="utf-8")
    img = tmp_path / "g.png"
    Image.new("RGB", (2400, 1350), "blue").save(img)
    assert ai_photo.main([str(md), str(img)]) == 0
    text = md.read_text(encoding="utf-8")
    assert "photo: /img/ai/20261220_korea_x.webp" in text
    assert text.endswith("본문\n")
    with Image.open(tmp_path / "ai" / "20261220_korea_x.webp") as im:
        assert im.width == 1600
    assert ai_photo.has_photo(text)


def test_has_photo_detects_inline_and_empty():
    assert not ai_photo.has_photo("---\nphoto: ''\n---\n본문")
    assert ai_photo.has_photo("---\nid: a\n---\n![x](y)")


def test_copy_ai_images_only_wanted(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    for n in ("a", "b"):
        Image.new("RGB", (800, 600), "red").save(src / f"{n}.webp")
    out = tmp_path / "out"
    n = ai_images.copy_ai_images(str(out), source=str(src), photos=["/img/ai/a.webp", "/img/guam/z.webp"])
    assert n == 1
    assert os.path.exists(out / "img" / "ai" / "a.webp")
    assert os.path.exists(out / "og" / "ai" / "a.jpg")
    assert not os.path.exists(out / "img" / "ai" / "b.webp")


def test_queue_then_fetch(tmp_path, monkeypatch):
    import io
    monkeypatch.setattr(ai_photo, "OUT_DIR", str(tmp_path / "ai"))
    monkeypatch.setattr(ai_photo, "QUEUE", str(tmp_path / "q.json"))
    md = tmp_path / "20261220_guam_y.md"
    md.write_text("---\nid: b\nstatus: approved\n---\n\n본문\n", encoding="utf-8")
    assert ai_photo.queue(str(md), "https://cdn.example/x.png") == "/img/ai/20261220_guam_y.webp"
    assert "photo: /img/ai/20261220_guam_y.webp" in md.read_text(encoding="utf-8")

    buf = io.BytesIO()
    Image.new("RGB", (1000, 560), "green").save(buf, "PNG")

    class R:
        content = buf.getvalue()
        def raise_for_status(self):
            pass

    class C:
        calls = 0
        def get(self, url):
            C.calls += 1
            return R()

    assert ai_photo.fetch_queue(C()) == 1
    assert (tmp_path / "ai" / "20261220_guam_y.webp").exists()
    assert ai_photo.fetch_queue(C()) == 0      # 이미 구운 것은 다시 받지 않는다
    assert C.calls == 1


def test_missing_ai_file_is_not_shown(tmp_path):
    assert not ai_images.exists("/img/ai/nope.webp", source=str(tmp_path))
    (tmp_path / "yes.webp").write_bytes(b"x")
    assert ai_images.exists("/img/ai/yes.webp", source=str(tmp_path))
    assert not ai_images.exists("/img/guam/yes.webp", source=str(tmp_path))


def test_reuse_picks_closest_existing_image(tmp_path, monkeypatch):
    from tools import ai_photo
    out = tmp_path / "ai"; out.mkdir()
    for n in ["20261201_japan_osaka-castle-night", "20261202_guam_beach-sunset", "20261203_japan_tokyo-tower"]:
        (out / f"{n}.webp").write_bytes(b"x")
    monkeypatch.setattr(ai_photo, "_photo_use_counts", lambda: {})
    assert ai_photo.reuse_for("content/review/20261225_japan_osaka-castle-lights.md", str(out)) \
        == "/img/ai/20261201_japan_osaka-castle-night.webp"
    # 겹치는 말이 없으면 같은 지역
    assert ai_photo.reuse_for("content/review/20261225_guam_new-route.md", str(out)) \
        == "/img/ai/20261202_guam_beach-sunset.webp"


def test_reuse_uses_curated_pool_when_no_topic_match(tmp_path, monkeypatch):
    from tools import ai_photo
    out = tmp_path / "ai"; out.mkdir()
    for n in ["20261102_movie_cute-plush-no1", "20260925_ent_chuseok_boxoffice"]:
        (out / f"{n}.webp").write_bytes(b"x")
    monkeypatch.setattr(ai_photo, "_photo_use_counts", lambda: {})
    monkeypatch.setattr(ai_photo, "CURATED", {"movie": ["20260925_ent_chuseok_boxoffice"]})
    assert ai_photo.reuse_for("content/review/20261225_movie_arthouse-records.md", str(out)) \
        == "/img/ai/20260925_ent_chuseok_boxoffice.webp"
