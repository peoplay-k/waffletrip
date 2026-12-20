"""AI 로 만든 기사 이미지를 지면에 싣는다 (2026-12-20 사장님: "사진이 없다 그러면 인위적으로
만들어서 … 무조건 사진 있게끔").

직접 찍은 사진(NAS)·자유 이용 사진이 다 떨어진 지역이 많아 사흘 동안 기사 62편 중 1편에만
사진이 붙었다. 그래서 사진이 없는 기사에는 AI 로 만든 이미지를 붙인다.

- 실사가 아니므로 사진 매니페스트(assets/photos/manifest.json)에 넣지 않는다. 자동 배정에도
  들어가지 않고, 기사 앞머리 `photo: /img/ai/<이름>.webp` 로만 붙는다.
- 캡션은 반드시 'AI 생성 이미지'다(article.html). 독자가 실제 현장 사진으로 오해하지 않게.
- 실존 인물·상표·글자는 그리지 않는다(tools/ai_photo.py 의 프롬프트 규칙).
"""
from __future__ import annotations

import glob
import os
import shutil

from src.photos import OG_SIZE

SOURCE = os.path.join("assets", "photos", "ai")   # 발행 작업이 assets/photos 를 커밋한다
WEB_PREFIX = "/img/ai/"


def is_ai(photo: str | None) -> bool:
    return bool(photo) and str(photo).startswith(WEB_PREFIX)


def exists(photo: str | None, source: str = SOURCE) -> bool:
    """/img/ai/x.webp 의 원본이 아직 안 받아졌으면 False — 깨진 그림을 걸지 않는다."""
    return is_ai(photo) and os.path.exists(os.path.join(source, os.path.basename(str(photo))))


def copy_ai_images(out_dir: str, source: str = SOURCE, photos=None) -> int:
    """assets/photos/ai/*.webp → /img/ai/ + 공유 카드 /og/ai/*.jpg. photos 를 주면 그것만."""
    from PIL import Image, ImageOps
    want = None if photos is None else {os.path.basename(str(p)) for p in photos if is_ai(p)}
    n = 0
    img_dir, og_dir = os.path.join(out_dir, "img", "ai"), os.path.join(out_dir, "og", "ai")
    for path in sorted(glob.glob(os.path.join(source, "*.webp"))):
        base = os.path.basename(path)
        if want is not None and base not in want:
            continue
        os.makedirs(img_dir, exist_ok=True)
        os.makedirs(og_dir, exist_ok=True)
        shutil.copy2(path, os.path.join(img_dir, base))
        with Image.open(path) as im:
            ImageOps.fit(im.convert("RGB"), OG_SIZE, Image.LANCZOS).save(
                os.path.join(og_dir, os.path.splitext(base)[0] + ".jpg"), "JPEG", quality=82, optimize=True)
        n += 1
    return n
