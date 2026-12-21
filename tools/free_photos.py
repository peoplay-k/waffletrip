#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""자유 이용 인물 사진 — 위키데이터 대표 사진(P18)과 위키미디어 공용 라이선스 (2026-10-17).

방송사 보도 스틸은 무단 게재 금지라 못 쓴다. 대신 출연자 사진 가운데 CC·퍼블릭
도메인·공공누리로 풀린 것을 출처를 밝혀 쓴다(사장님 결정).

**동명이인을 막는 것이 핵심이다.** 이름만으로 사진을 찾으면 시인 김광규 사진이 배우
김광규 기사에 붙는다(2026-10-17 실측: 위키데이터에 둘 다 있고 둘 다 사진이 있다).
그래서 위키데이터 설명에 배우·가수·방송인 같은 직업이 있는 항목의 대표 사진만 쓴다.
라이선스가 확인되지 않으면 쓰지 않는다.

    python3 tools/free_photos.py 이서진 지석진
"""
from __future__ import annotations

import html
import re
import sys

import httpx

UA = {"User-Agent": "PeopleRoadBot/1.0 (https://waffletrip.com; editorial photo credits)"}
WD = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
JOBS = re.compile(r"배우|가수|방송인|개그맨|코미디언|아나운서|진행자|연예인|모델|래퍼|아이돌|감독|"
                  r"actor|actress|singer|entertainer|comedian|presenter|television personality|"
                  r"announcer|rapper|idol|director", re.I)
# 그룹(걸그룹·보이그룹·밴드)도 대표 사진이 있으면 쓴다(2026-11-05 사장님: "연예기사는 인터넷에서
# 활용할 수 있는 이미지들 체크하고 올리자. 글만 있으니 너무 별로야"). 연예 화제 기사의 주인공이
# 그룹인 날이 많다 — 리센느·싸이커스·방탄소년단. 사람과 같은 동명이인 규칙으로, 위키데이터가
# 음악 그룹으로 분류한 항목만 받는다.
GROUPS = {"Q215380", "Q641066", "Q216337", "Q5741069", "Q2088357"}   # 음악 그룹·걸그룹·보이밴드·록밴드·뮤지컬 앙상블
FREE = re.compile(r"^(CC BY|CC0|Public domain|PD|KOGL|공공누리)", re.I)
THUMB = 960


def _desc(entity: dict) -> str:
    d = entity.get("descriptions") or {}
    return " ".join((d.get(k) or {}).get("value", "") for k in ("ko", "en"))


def person_image(c: httpx.Client, name: str) -> dict | None:
    """연예인으로 확인된 사람의 대표 사진 파일명. {qid, label, desc, file} 또는 None."""
    found = c.get(WD, params={"action": "wbsearchentities", "search": name, "language": "ko",
                              "uselang": "ko", "type": "item", "limit": 5, "format": "json"}).json()
    # 이름이 표제어이거나 별칭으로 정확히 맞는 항목(BTS ↔ 방탄소년단). 부분 일치는 받지 않는다.
    hits = [h for h in found.get("search") or []
            if h.get("label") == name or (h.get("match") or {}).get("text") == name]
    if not hits:
        return None
    ents = c.get(WD, params={"action": "wbgetentities", "ids": "|".join(h["id"] for h in hits),
                             "props": "claims|descriptions", "languages": "ko|en",
                             "format": "json"}).json().get("entities") or {}
    for h in hits:                                   # 검색 순위대로
        e = ents.get(h["id"]) or {}
        claims = e.get("claims") or {}
        kinds = {cl["mainsnak"].get("datavalue", {}).get("value", {}).get("id")
                 for cl in claims.get("P31") or []}
        person = "Q5" in kinds and JOBS.search(_desc(e))
        if not (person or kinds & GROUPS):
            continue
        # 대표 사진(P18)이 없어도 공용 분류(P373)가 있으면 그 분류의 자유 이용 사진을 쓴다
        # (2026-12-21 사장님: "연예기사도 사진 쓸수있으면 무조건쓰자"). 대표 사진만 보던 때는
        # 12월 연예 기사 200편 가운데 20편에만 사진이 붙었다.
        file = _claim_value(claims, "P18")
        category = _claim_value(claims, "P373")
        if not (file or category):
            continue
        return {"qid": h["id"], "label": name, "desc": _desc(e).strip(),
                "file": file, "category": category}
    return None


def _claim_value(claims: dict, prop: str) -> str | None:
    for cl in claims.get(prop) or []:
        v = (cl.get("mainsnak") or {}).get("datavalue", {}).get("value")
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


CATEGORY_TRIES = 8
# 분류에서는 사진(jpg)만 받는다. png·svg 는 대개 로고·앨범 표지·서명이다 — 2026-12-22 아이유 분류에서
# 'Lilac_logo.png'(앨범 로고)가 사진으로 잡혔다. 파일 이름에 로고·표지 같은 말이 있어도 버린다.
_IMAGE_FILE = re.compile(r"\.jpe?g$", re.I)
_NOT_PORTRAIT = re.compile(r"logo|cover|album|poster|signature|autograph|sign\b|wordmark|emblem|"
                           r"표지|로고|서명|포스터", re.I)


def category_files(c: httpx.Client, category: str, limit: int = 30) -> list[str]:
    """공용 분류에 바로 든 사진 파일 이름(최근 올린 것부터). 하위 분류는 보지 않는다 —
    '○○의 앨범 표지' 같은 하위 분류에 엉뚱한 그림이 섞인다."""
    r = c.get(COMMONS, params={"action": "query", "list": "categorymembers",
                               "cmtitle": f"Category:{category}", "cmtype": "file",
                               "cmsort": "timestamp", "cmdir": "desc", "cmlimit": limit,
                               "format": "json"}).json()
    names = [m.get("title", "").removeprefix("File:")
             for m in (r.get("query") or {}).get("categorymembers") or []]
    return [n for n in names if _IMAGE_FILE.search(n) and not _NOT_PORTRAIT.search(n)]


def file_credit(c: httpx.Client, filename: str) -> dict | None:
    """공용 파일의 썸네일 주소·라이선스·작성자. 자유 라이선스가 아니면 None."""
    r = c.get(COMMONS, params={"action": "query", "titles": f"File:{filename}", "prop": "imageinfo",
                               "iiprop": "url|extmetadata", "iiurlwidth": THUMB,
                               "format": "json"}).json()
    page = next(iter((r.get("query") or {}).get("pages", {}).values()), {})
    info = (page.get("imageinfo") or [None])[0]
    if not info:
        return None
    meta = info.get("extmetadata") or {}
    lic = (meta.get("LicenseShortName") or {}).get("value", "")
    if not FREE.search(lic):
        return None
    artist = html.unescape(re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", ""))).strip()
    url = (info.get("thumburl") or info.get("url") or "").split("?", 1)[0]   # 추적 꼬리를 뗀다
    return {"url": url, "page": info.get("descriptionurl"),
            "license": lic, "artist": re.sub(r"\s+", " ", artist)[:60] or "작성자 미상"}


def photo_for(c: httpx.Client, name: str) -> dict | None:
    person = person_image(c, name)
    if not person:
        return None
    candidates = [person["file"]] if person.get("file") and not _NOT_PORTRAIT.search(person["file"]) else []
    if person.get("category"):
        try:
            candidates += [f for f in category_files(c, person["category"]) if f not in candidates]
        except Exception:  # noqa: BLE001 — 분류를 못 읽어도 대표 사진은 쓴다
            pass
    for filename in candidates[:CATEGORY_TRIES]:
        credit = file_credit(c, filename)
        if credit and (credit["url"] or "").startswith("https://upload.wikimedia.org/"):
            return {**person, "file": filename, **credit}
    return None


def markdown_line(p: dict) -> str:
    """기사 본문 한 줄. 캡션에 이름·작성자·라이선스·출처를 모두 적는다(CC BY 조건)."""
    return (f"![{p['label']} · 사진 {p['artist']} · {p['license']} · 위키미디어 공용]"
            f"({p['url']})")


def photos_for_names(names: list[str], limit: int = 40) -> dict[str, dict]:
    out: dict[str, dict] = {}
    with httpx.Client(headers=UA, timeout=20, follow_redirects=True) as c:
        for name in names[:limit]:
            if name in out:
                continue
            try:
                p = photo_for(c, name)
            except Exception:
                p = None
            if p:
                out[name] = p
    return out


if __name__ == "__main__":
    for n, p in photos_for_names(sys.argv[1:]).items():
        print(n, "|", p["desc"], "|", p["license"], "|", p["artist"])
        print("   ", markdown_line(p))
