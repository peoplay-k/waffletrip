#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""사진이 없는 기사에 AI 로 만든 이미지를 붙인다 (2026-12-20 사장님: "무조건 사진 있게끔").

순서는 늘 같다 — ① 직접 찍은 사진(NAS·편집실 업로드) ② 자유 이용 사진(위키미디어)
③ 그래도 없으면 AI 이미지. ③만 이 도구가 한다. 캡션은 지면에서 'AI 생성 이미지 · 실제 현장
사진이 아닙니다'로 붙는다(src/render/templates/article.html).

이미지를 만들 때 지킬 것(프롬프트 규칙):
- 실존 인물(연예인·정치인·기업인)을 그리지 않는다. 얼굴이 알아볼 수 있게 나오는 사람도 넣지 않는다.
- 회사 로고·상표·간판 글자·숫자를 넣지 않는다. 기사에 없는 사건 장면(사고·시위)을 꾸미지 않는다.
- 기사의 장소·주제를 일반적인 풍경·사물로 보여 준다(공항 탑승구, 해변, 무대 조명, 축제 등불 …).

    python3 tools/ai_photo.py content/review/<기사>.md <내려받은 이미지>
    python3 tools/ai_photo.py --missing 20261220     # 그날 사진 없는 기사 목록
    python3 tools/ai_photo.py --queue <기사> <이미지 주소>   # 받기는 발행 작업에 맡긴다
    python3 tools/ai_photo.py --fetch                # 대기열을 받아 굽는다(발행 작업)

예약 에이전트의 작업 컨테이너는 이미지 서버(cloudfront)에 닿지 않는다. 그래서 기사 앞머리
photo 만 먼저 달고 주소는 대기열(data/ai_photos.json)에 적는다. 발행 작업의 '자유 이용 사진'
단계(tools/free_region_photos.py)가 대기열을 받아 assets/photos/ai/ 에 굽고, 지면은 파일이
있는 그림만 건다(src/render/site.py) — 받기 전에는 사진 자리가 비지 깨지지 않는다.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "assets", "photos", "ai")
QUEUE = os.path.join(ROOT, "data", "ai_photos.json")   # 이름 → 만든 이미지 주소. 발행 작업이 받아 굽는다
WIDTH = 1600


def has_photo(text: str) -> bool:
    """앞머리 photo 나 본문 그림(![…])이 있으면 사진이 있는 기사다."""
    front, _, body = text.partition("\n---\n")
    m = re.search(r"^photo:\s*(.+)$", front, re.M)
    if m and m.group(1).strip() not in ("", "''", '""', "null"):
        return True
    return "![" in body


def missing(day: str) -> list[str]:
    out = []
    for p in sorted(glob.glob(os.path.join(ROOT, "content", "review", f"{day}_*.md"))):
        with open(p, encoding="utf-8") as f:
            if not has_photo(f.read()):
                out.append(os.path.relpath(p, ROOT))
    return out


def bake(src: str, name: str) -> str:
    from PIL import Image, ImageOps
    os.makedirs(OUT_DIR, exist_ok=True)
    dst = os.path.join(OUT_DIR, name + ".webp")
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        if im.width > WIDTH:
            im = im.resize((WIDTH, round(im.height * WIDTH / im.width)), Image.LANCZOS)
        im.save(dst, "WEBP", quality=80, method=6)
    return dst


def set_photo(md_path: str, web: str) -> None:
    with open(md_path, encoding="utf-8") as f:
        text = f.read()
    if not text.startswith("---\n"):
        raise SystemExit(f"앞머리가 없다: {md_path}")
    end = text.index("\n---\n", 4)
    front, rest = text[4:end], text[end:]
    if re.search(r"^photo:", front, re.M):
        front = re.sub(r"^photo:.*$", f"photo: {web}", front, flags=re.M)
    else:
        front = front + f"\nphoto: {web}"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("---\n" + front + rest)


def load_queue() -> dict:
    import json
    try:
        with open(QUEUE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def queue(md_path: str, url: str) -> str:
    """기사에 photo 를 달고 주소를 대기열에 적는다. 파일은 발행 작업이 받는다."""
    import json
    if not url.startswith("https://"):
        raise SystemExit(f"https 주소가 아니다: {url}")
    name = os.path.splitext(os.path.basename(md_path))[0]
    q = load_queue()
    q[name] = url
    os.makedirs(os.path.dirname(QUEUE), exist_ok=True)
    with open(QUEUE, "w", encoding="utf-8") as f:
        json.dump(q, f, ensure_ascii=False, indent=1, sort_keys=True)
    web = f"/img/ai/{name}.webp"
    set_photo(md_path, web)
    return web


def fetch_queue(client=None) -> int:
    """대기열에서 아직 안 구운 이미지를 받아 굽는다. 실패한 것은 다음 실행에 다시 한다."""
    import tempfile
    q = load_queue()
    todo = {n: u for n, u in q.items() if not os.path.exists(os.path.join(OUT_DIR, n + ".webp"))}
    if not todo:
        return 0
    own = client is None
    if own:
        import httpx
        client = httpx.Client(timeout=60, follow_redirects=True)
    done = 0
    try:
        for name, url in sorted(todo.items()):
            try:
                r = client.get(url)
                r.raise_for_status()
                with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as tmp:
                    tmp.write(r.content)
                bake(tmp.name, name)
                os.unlink(tmp.name)
                done += 1
            except Exception as e:  # 한 장 실패로 나머지를 버리지 않는다
                print(f"  AI 이미지 받기 실패 {name}: {e}", file=sys.stderr)
    finally:
        if own:
            client.close()
    print(f"  AI 이미지 {done}/{len(todo)}장 구움 → assets/photos/ai/")
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("article", nargs="?")
    ap.add_argument("image", nargs="?")
    ap.add_argument("--missing")
    ap.add_argument("--queue", action="store_true")
    ap.add_argument("--fetch", action="store_true")
    a = ap.parse_args(argv)
    if a.fetch:
        fetch_queue()
        return 0
    if a.queue:
        print(queue(a.article, a.image))
        return 0
    if a.missing:
        print("\n".join(missing(a.missing)))
        return 0
    if not (a.article and a.image):
        ap.error("기사와 이미지를 주거나 --missing 날짜")
    name = os.path.splitext(os.path.basename(a.article))[0]
    bake(a.image, name)
    web = f"/img/ai/{name}.webp"
    set_photo(a.article, web)
    print(web)
    return 0


if __name__ == "__main__":
    sys.exit(main())
