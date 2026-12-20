"""정규화된 항목을 정적 HTML 로 만든다.

이 모듈은 수집 과정을 모른다. 항목 리스트와 출력 경로만 받는다.

지면은 두 채널이다 — 여행(지역면 + 여행 부문)과 연예(연예 부문). 피플로드는
인터넷신문 중 전문매체, 네이버 기준 '문화' 영역으로 간다(2026-09-16 편집국장).
연예 기사는 region 이 없다. 지역면·도시면·사진 자동 배정·환율 패널은 전부
region 기준이므로 연예 기사는 거기 섞이지 않고 /ent/ 아래에서만 산다.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from src.desks import (BEATS, DESK_DUTIES, ENT_DESK, GENERAL_REPORTER,
                       byline_for, staff_table)
from src.photos import (photo_credits, assign as assign_photos, copy_into, load_manifest, og_path,
                        photo_dims, photo_places, render_og_images,
                        load_used, save_used)
from src.render.md import highlight as md_highlight, maps_of, render as md_render, summary_lines
from src.cities import CITY_NAMES, CITY_REGION, cities_of, group_by_city
from src.topics import (ENT_ALIASES, ENT_TOPIC_DESCS, ENT_TOPIC_NAMES, ENT_TOPICS,
                        STARTRIP, TOPIC_ALIASES, TOPIC_DESCS, TOPIC_NAMES, TOPICS,
                        ent_category_of, group_by_ent_topic, group_by_topic, is_ent,
                        topic_of)

from src.models import CHANNEL_NAMES, Item

# 제호. 2026-09-16 편집국장 제안 — "피플레이 이름 맞춰서 피플로드라고 하셔도 되고.
# 그렇게 하면 엔터까지 담을 수 있잖아요. 사람이니까." 2026-09-25 사장님이 확정.
# 와플트립은 "여행 사이트 같다"(국장)라 신문 제호로 맞지 않았다.
# 이름·도메인·연락처의 정본은 src/brand.py 다. 여기 이름들은 그것을 다시 내보낸다 —
# 템플릿과 테스트가 site.SITE_NAME 을 오래 써 왔기 때문이다.
from src.brand import legal_lines
from src.brand import (CONTACT_EMAIL, DOMAIN, SITE_KIND, SITE_NAME, SITE_NAME_EN,
                       SITE_TAGLINE, SITE_URL)

from src.models import DESTINATIONS, REGION_NAMES, VISIBLE_REGIONS  # 정본은 config/site.json
from src import site_config as _sc
# 홈 배치 — 편집실 '홈 배치'(config/site.json home). 빠진 칸은 기본값.
HOME = _sc.home(_sc.CONFIG)
from src.render.tv_cards import attach_tv_cards

# 지역별 상품 사이트. 확인된 것만 넣는다 — 다른 지역 페이지에 엉뚱한 브랜드를
# 붙이면 브랜드가 섞인다. 빈 값이면 상품 버튼을 그리지 않는다.
# 지역별 자사 상품 사이트.
#
# **소유가 확인된 곳만 넣는다.** 2026-09-01 에 사업자등록번호(220-88-17836)·
# 대표자명·여행업등록번호(제2015-33호)로 대조해 4곳을 확인했다.
#
# 빈 값 3개는 몰라서 비운 게 아니라 **일부러 비운 것이다.**
#   hawaii   — hawaiiplay.com 은 도메인 판매 안내 페이지다 (우리 것이 아니다)
#   vietnam  — vietnamplay.com 은 빈 사이트다
#   jeju     — jejuplay.com 은 제주 유흥 정보 사이트로, 전혀 다른 사업자다.
#              여기에 링크를 걸면 여행 신문이 유흥 사이트를 홍보하는 꼴이 된다.
#
# 나중에 실제 사이트가 생기면 그때 채운다. 확인 없이 채우지 않는다 —
# 예전에 전부 guamplay.com 으로 채워져 하와이 페이지에 괌 여행사가 붙어 있었다.
PRODUCT_LINKS = {
    "guam": "https://guamplay.com",
    "saipan": "https://saipanplay.com",
    "hawaii": "",
    "vietnam": "",
    "kota": "https://kotaplay.com",
    "laos": "https://laosplay.com",
    "jeju": "",
    # 아래 셋은 판매 상품이 없다. 독자를 부르는 지역이고
    # 상품 전환은 괌·사이판·코타·라오스가 맡는다.
    "japan": "",
    "thailand": "",
    "taiwan": "",
    "korea": "",
    "industry": "",          # 업계 공통면 — 목적지가 없어 상품도 없다
}

# ★상업 요소 게이트. 네이버 뉴스 제휴 심사까지(2027년 신청 → 2028년 심사) 지면에
# 상품 링크·제휴 링크·전화번호·광고를 두지 않는다. 네이버는 정성평가로 "광고가
# 가독성을 얼마나 해치느냐"를 보고, 여행 매체는 "순결을 끝까지 유지"해야 한다
# (2026-09-16 편집국장 01:03:33~01:05:59). 판매 유도는 SNS 파생 채널로 옮긴다.
# 등록 뒤에 켤 때도 국장 방식대로 한다 — 네이버용 기사와 링크 있는 구글용 기사를
# 따로 낸다. PRODUCT_LINKS 자체는 그때를 위해 남긴다.
COMMERCIAL_LINKS = False


def product_link_for(region: str) -> str:
    """지면에 그릴 상품 링크. 게이트가 닫혀 있으면 어느 지역이든 빈 값이다."""
    if not COMMERCIAL_LINKS:
        return ""
    return PRODUCT_LINKS.get(region, "")


# 피플레이와 함께 여행한 스타 명부. 여행과 연예가 실제로 만나는 우리만의 자료다.
# 동의(consent) 없는 항목은 지면에 나가지 않는다 — 연예인 이름을 상업 매체가
# 쓰는 것은 초상권·퍼블리시티권 문제라 소속사 서면 동의가 먼저다.
STAR_TRIPS = os.path.join("data", "star_trips.yaml")


def load_star_trips(path: str | None = None) -> list[dict]:
    import yaml
    try:
        with open(path or STAR_TRIPS, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        return []
    rows = []
    for row in data.get("entries") or []:
        if not isinstance(row, dict) or not row.get("consent"):
            continue
        if not (row.get("name") or "").strip():
            continue
        rows.append({
            "name": str(row.get("name", "")).strip(),
            "group": str(row.get("group") or "").strip(),
            "region": str(row.get("region") or "").strip(),
            "region_name": REGION_NAMES.get(str(row.get("region") or ""), str(row.get("region") or "")),
            "place": str(row.get("place") or "").strip(),
            "when": str(row.get("when") or "").strip(),
            "play": str(row.get("play") or "").strip(),
            "purpose": str(row.get("purpose") or "").strip(),
            "article": str(row.get("article") or "").strip(),
        })
    # 최근 것이 위로
    rows.sort(key=lambda r: r["when"], reverse=True)
    return rows

# 하위 경로 배포용 접두사. GitHub Pages 는 커스텀 도메인이 없으면
# https://<user>.github.io/<repo>/ 에서 서비스한다. 우리 링크는 전부 "/..." 로
# 시작하므로 브라우저가 그것을 **도메인 루트**에서 찾아 전부 404 가 난다.
# 사진도 기사 링크도 CSS 도 통째로 깨진다 — localhost 는 루트라 멀쩡해 보였다.
# 커스텀 도메인이 붙으면 빈 값으로 두면 된다.
BASE_PATH = os.environ.get("WAFFLE_BASE_PATH", "").rstrip("/")


def load_analytics(path: str = "analytics.yaml") -> dict:
    """방문 분석·검색 노출 설정. 없거나 깨져도 빌드는 돈다."""
    import yaml
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        return {}
    return {k: str(v).strip() for k, v in data.items() if v}

# href="/..." src="/..." 만 바꾼다. "//cdn" 같은 프로토콜 상대 URL 은 건드리지 않는다.
_ABS_LINK = re.compile(r'(href|src)="/(?!/)')


def with_base(html: str, base: str = None) -> str:
    base = BASE_PATH if base is None else base.rstrip("/")
    if not base:
        return html
    return _ABS_LINK.sub(rf'\1="{base}/', html)

TOP_PER_REGION = 3

_HANGUL = re.compile(r"[가-힣]")


def load_video(src: str = os.path.join("static", "video")) -> dict | None:
    """가장 최근에 만든 숏폼. 없으면 None — 홈에서 그 자리를 통째로 뺀다.

    영상 옆에 무엇을 인용했는지 함께 싣는다. 사실은 각 매체의 보도이고
    우리가 한 것은 고르고 묶은 일이다. 화면 밖에서도 그 사실을 밝힌다.
    """
    if not os.path.isdir(src):
        return None
    # 홈에는 롱폼을 건다. 쇼츠는 세로라 지면에 얹으면 자리를 많이 먹고,
    # 원래 인스타·틱톡·쇼츠로 나가는 물건이다.
    # 홈에 거는 것은 **롱폼 한 편**으로 못박는다. 예전에는 파일명을 정렬해
    # 마지막 것을 집었는데, 이름순은 내용과 아무 상관이 없다. 숏폼을 매일
    # 굽기 시작하면 도시 이름에 따라 세로 영상이 홈을 차지할 수 있다.
    WEEK = "peopleroad-week.json"
    if os.path.exists(os.path.join(src, WEEK)):
        metas = [WEEK]
    else:
        metas = sorted(f for f in os.listdir(src)
                       if f.endswith(".json") and "shorts" not in f
                       and "silent" not in f)
    if not metas:
        return None
    with open(os.path.join(src, metas[-1]), encoding="utf-8") as fh:
        meta = json.load(fh)
    name = metas[-1].rsplit(".", 1)[0] + ".mp4"
    if not os.path.exists(os.path.join(src, name)):
        return None
    meta["src"] = f"/video/{name}"
    return meta


def is_commentary(item) -> bool:
    """우리가 써서 사람이 승인한 해설 기사인가.

    publish_drafts 가 발행할 때 id 앞에 'c-' 를 붙인다. 원본 기사 id 는 순수
    16진수라 접두사가 있으면 겹치지 않는다 — 그 접두사가 곧 표식이다.
    """
    return (getattr(item, "id", "") or "").startswith("c-")


def page_order(articles: list) -> list:
    """배정할 때 쓰는 지면 순서. 사진 유무만 빼고 front_order 와 같다.

    사진을 나눠주는 순서가 지면에 깔리는 순서와 다르면, 같은 장면을 흩어놔도
    소용이 없다. 2026-09-14 실측: 사이판면 위 네 기사가 같은 연사(_01~_04)를
    받았다. 배정은 수집 순서로 돌고 지면은 front_order 로 다시 세우니, 흩은
    자리가 지면에서 도로 붙었다.

    front_order 의 "사진 있는 것을 앞으로" 항만 뺀다. 배정 전이라 아직
    아무도 사진이 없어서 그 항은 여기서 쓸 수가 없다 — 그게 지금 정하려는
    값이다. 나머지(한글 먼저, 데이터 기사는 뒤로, 안에서는 최신순)는 같다.
    """
    return sorted(articles, key=lambda a: (
        1 if getattr(a, "section", "") == "data" else 0,
        0 if _HANGUL.search(a.title or "") else 1,
    ))


def front_order(articles: list) -> list:
    """지면 순서. 한글 제목을 앞으로 당긴다.

    우리 독자는 한국어로 읽는다. 현지 매체(Beat of Hawaii, VnExpress 등)를
    인용하면 제목이 영문 그대로 들어오는데, 최신순으로만 세우면 이것들이
    톱기사와 헤드라인 띠를 차지한다. 한국어 신문 1면에 "Hurricane Lowell
    remains a powerful category 4 system" 이 톱으로 걸리는 꼴이었다.

    버리지는 않는다 — 현지발 소식은 국제면의 재료다. 앞자리만 양보시킨다.
    같은 묶음 안에서는 원래대로 최신순을 지킨다(정렬이 안정적이므로).
    """
    # 데이터 기사(환율·날씨)는 1면 톱이 아니다. 매일 나오는 표이지 그날의
    # 뉴스가 아니다. 사진 우선 규칙 때문에 톱으로 올라온 적이 있다.
    data = [a for a in articles if getattr(a, "section", "") == "data"]
    news = [a for a in articles if getattr(a, "section", "") != "data"]
    korean = [a for a in news if _HANGUL.search(a.title or "")]
    rest = [a for a in news if not _HANGUL.search(a.title or "")] + data
    # 한글 기사 안에서는 사진 있는 것을 앞으로. 신문 1면에는 사진 기사가 온다.
    # 사진이 붙는 기사가 전체의 일부뿐이라(자사 촬영본만 쓰므로) 최신순으로만
    # 세우면 1면이 글자만으로 채워지는 날이 생긴다.
    #
    # 다만 우리가 쓴 해설은 사진이 없어도 앞자리에 둔다. 사진을 지역별로
    # 배정하는데 일본·대만처럼 자사 촬영본이 적은 지역은 돌아갈 사진이 없다.
    # 실측(2026-09-08): 그날 쓴 해설 세 편이 사진이 없다는 이유로 사진 붙은
    # 인용 기사 일흔 건 뒤로 밀려 1면에 한 건도 걸리지 못했다. 남의 기사를
    # 앞에 세우고 자기 기사를 뒤로 보내는 지면은 없다.
    #
    # 최신순은 그대로 지킨다(정렬이 안정적이므로). 그래서 오래된 해설이
    # 계속 1면을 차지하지 않는다 — 제 날짜 자리에 남는다.
    lead_group = [a for a in korean if a.photo or is_commentary(a)]
    return lead_group + [a for a in korean
                         if not (a.photo or is_commentary(a))] + rest

# 데이터 패널을 짧게 줄인다. 요약문은 우리가 만든 것이라 형식을 안다
# (src/fetch/json_api.py). 형식이 안 맞으면 원문을 그대로 쓴다 —
# 줄이려다 정보를 잃는 것보다 길게 나오는 편이 낫다.
_WEATHER_RE = re.compile(
    r"\S+\s+(?P<city>\S+)\s+(?P<sky>[^,]+),\s*최고\s*(?P<hi>-?\d+)°C"
    r"\s*·\s*최저\s*(?P<lo>-?\d+)°C(?:\s*·\s*강수확률\s*(?P<rain>\d+)%)?")
_FX_RE = re.compile(r"기준\s+(?P<unit>[\d,]+)\s+(?P<cur>[A-Z]{3})\s*=\s*약\s*(?P<krw>[\d,.]+)원")


def compact_fact(summary: str) -> str:
    """긴 사실 문장을 패널 한 줄로 줄인다."""
    m = _WEATHER_RE.search(summary or "")
    if m:
        out = f"{m['hi']}° / {m['lo']}°  {m['sky'].strip()}"
        if m["rain"]:
            out += f"  ·  비 {m['rain']}%"
        return out
    m = _FX_RE.search(summary or "")
    if m:
        return f"{m['unit']} {m['cur']}  {m['krw']}원"
    return summary or ""
_SLUG_STRIP = re.compile(r"[^\w가-힣]+", re.UNICODE)
# 경로 조각에 쓸 수 있는 문자. id·region 이 오염돼도 out_dir 밖으로 못 나가게 한다.
_SAFE_SEGMENT = re.compile(r"[^A-Za-z0-9_-]")
# href 에 넣어도 되는 스킴. 남의 사이트에서 긁어온 URL 을 그대로 쓰면
# javascript: 링크가 만들어진다.
_ALLOWED_SCHEMES = ("http://", "https://")
_TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates")


def safe_url(url: str) -> str:
    """href 에 넣어도 되는 URL 만 통과시킨다. 아니면 빈 문자열.

    수집한 링크는 남의 사이트가 준 값이다. Jinja 의 autoescape 는 HTML 특수문자만
    막고 URI 스킴은 거르지 않아서, javascript: 링크가 그대로 클릭 가능해진다.
    """
    stripped = (url or "").strip()
    if stripped.lower().startswith(_ALLOWED_SCHEMES):
        return stripped
    return ""


def _env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(_TEMPLATE_DIR),
        autoescape=select_autoescape(["html"]),
    )
    env.filters["safe_url"] = safe_url
    # 해설 기사 본문. md.render 가 이스케이프를 먼저 하므로 안전하다.
    env.filters["md"] = lambda text: Markup(md_render(text))
    # 지역면 패널에서도 같은 압축을 쓴다. 항목명은 템플릿이 따로 보여준다.
    env.filters["compact"] = compact_fact
    # 세 줄 요약(2026-11-16 사장님: 가독성) — 문장마다 한 줄, 숫자는 형광펜
    env.filters["three_lines"] = lambda t: [Markup(md_highlight(x)) for x in summary_lines(t)]
    # JSON-LD 는 이스케이프하면 &#34; 가 되어 파싱이 통째로 깨진다.
    # json.dumps 가 이미 안전한 문자열을 만든다.
    env.filters["ld"] = lambda t: Markup(t)
    # 샘플 표시는 제목에서 떼어 배지로 보낸다. 헤드라인마다 "[샘플]" 이 붙어
    # 있으면 지면이 통째로 미완성으로 보인다. 표시 자체는 없애지 않는다 —
    # 사이트가 공개돼 있어 실제 취재로 오인되면 안 된다.
    env.filters["clean_title"] = lambda t: (t or "").replace("[샘플] ", "", 1)
    env.tests["sample"] = lambda t: (t or "").startswith("[샘플]")
    return env


def slugify(text: str) -> str:
    slug = _SLUG_STRIP.sub("-", (text or "").lower()).strip("-")
    return slug[:40].strip("-") or "article"


_OUTLET_TAIL = re.compile(r"\s+[-–|]\s+([^\s\-–|]{2,15})$")


def source_label(item) -> str:
    """'원문 보기:' 옆에 적을 이름.

    인용(B)은 원문 매체 이름이 서명이라 그대로 쓴다. 우리 기사(C)의 서명은 우리 기자라
    그걸 원문 이름으로 쓰면 "원문 보기: 김태성 기자" 가 남의 기사로 연결된다.
    그때는 원문 주소의 도메인을 적는다.
    """
    if getattr(item, "grade", "") == "B":
        return getattr(item, "source_name", "") or ""
    return outlet_or_domain("\ufffd", getattr(item, "source_url", "") or "")


def outlet_or_domain(source_name: str, source_url: str) -> str:
    """매체 이름이 깨져 왔으면(EUC-KR 페이지를 잘못 읽은 "�����Ź�") 원문 도메인으로 대신한다.

    수집 쪽은 고쳤지만(resolve.decode_page) 이미 기록된 항목은 그대로라 뉴스 지면에
    깨진 글자가 실렸다(2026-09-25). 이름을 지어내지 않고 도메인만 밝힌다.
    """
    if "\ufffd" not in source_name:
        return source_name
    from urllib.parse import urlparse
    host = urlparse(source_url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host or "출처 미상"


def strip_outlet_suffix(title: str, source_name: str = "") -> str:
    """제목 끝의 " - 매체명" 을 뗀다.

    구글뉴스 피드는 제목 뒤에 " - 머니투데이" 를 붙여 준다. 수집 단계에서 떼지만
    이전에 들어온 것과 다른 경로로 온 것이 남아 지면에 "… - 머니투데이" 로 실렸다
    (2026-09-25 실측 9건). 꼬리가 띄어쓰기 없는 짧은 한 덩어리일 때만 뗀다 —
    "제주 - 서귀포 1박" 처럼 본문 일부인 경우는 뒤에 더 말이 붙는다.
    """
    title = (title or "").strip()
    m = _OUTLET_TAIL.search(title)
    if not m:
        return title
    tail = m.group(1)
    head = title[: m.start()].strip()
    if len(head) < 8:
        return title
    if source_name and tail.lower() == source_name.strip().lower():
        return head
    # 매체명이 아니면 숫자·단위 같은 꼬리는 남긴다("… - 2편").
    if re.fullmatch(r"[0-9]+[가-힣A-Za-z%]*", tail):
        return title
    return head


def og_fallback_for(item) -> str:
    """사진 없는 기사의 공유 그림. 연예는 부문 카드, 그 밖에는 기본 카드.

    연예 기사에는 남의 사진을 못 쓰니(초상권) 사진이 거의 없다. 카톡·페북에
    보냈을 때 매번 같은 기본 카드가 나오는 대신 '피플로드 문화 · 영화'
    카드가 나온다. 파일이 없으면 기본 카드로 돌아간다.
    """
    if is_ent(item):
        cat = ent_category_of(item)
        rel = f"/og-ent-{cat}.jpg"
        if os.path.exists(os.path.join("static", rel.lstrip("/"))):
            return rel
    return "/og-default.jpg"


def tag_of(item) -> dict:
    """기사 앞에 붙는 작은 꼬리표와 그 링크. 여행은 지역면, 연예는 연예 부문.

    템플릿 여섯 곳이 `/{{ item.region }}/` 을 직접 만들고 있었다. 연예 기사는
    region 이 없어 그대로 두면 `//` 링크가 된다. 한 곳에서 정한다.
    """
    if is_ent(item):
        cat = ent_category_of(item)
        return {"href": f"/ent/{cat}/",
                "label": f"{CHANNEL_NAMES['ent']} · {ENT_TOPIC_NAMES.get(cat, cat)}"}
    region = getattr(item, "region", "") or ""
    return {"href": f"/{region}/" if region else "/",
            "label": REGION_NAMES.get(region, region)}


MOVED_URLS = os.path.join("data", "moved_urls.json")


def load_moved_urls(path: str | None = None) -> dict[str, str]:
    try:
        with open(path or MOVED_URLS, encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


_COUNTRY_REGIONS = {"japan", "thailand", "taiwan", "vietnam", "laos"}


def article_maps(item: Item) -> list[dict]:
    """기사 끝 지도. 본문의 `@map 장소` 가 있으면 그곳을, 없으면 여행 기사의 도시·지역을.

    2026-11-16 사장님: "마지막에 지도 첨부 필수, 관련된 곳 지도". 연예·업계·국내 기사는
    장소를 적어 둔 경우에만 단다(나라 전체 지도는 쓸모가 없다).
    """
    named = maps_of(item.body_md or "")[:2]
    if named:
        return [{"q": q, "z": 15} for q in named]
    if item.channel == "ent" or item.region in ("industry", "korea", ""):
        return []
    mine = cities_of(item)
    if mine and mine[0] in CITY_NAMES:
        return [{"q": CITY_NAMES[mine[0]], "z": 12}]
    name = REGION_NAMES.get(item.region, "")
    if not name:
        return []
    return [{"q": name, "z": 6 if item.region in _COUNTRY_REGIONS else 10}]


def article_url(item: Item) -> str:
    """기사 경로. id·region 도 정제한다.

    연예 기사는 /ent/<id8>-<slug>/ 다. 지역이 없으니 채널이 첫 칸을 맡는다.

    제목은 slugify 가 이미 정제하지만 id·region 은 그대로 경로에 들어간다.
    둘 중 하나에 "../" 가 섞이면 출력 디렉터리 밖에 파일이 써진다. 지금은
    id 가 sha1 이고 region 이 검증된 값이라 도달할 수 없지만, 방어가 없는 것과
    도달 못 하는 것은 다르다.
    """
    if is_ent(item):
        region = "ent"
    else:
        region = _SAFE_SEGMENT.sub("", item.region) or "etc"
    ident = _SAFE_SEGMENT.sub("", item.id)[:8] or "0"
    # 제목이 번역돼도 주소는 원제목으로 — 이미 색인된 주소가 바뀌면 죽은 링크가 된다.
    return f"/{region}/{ident}-{slugify(getattr(item, 'title_orig', None) or item.title)}/"


def short_url(item: Item) -> str:
    """제목 없이 id 만으로 되는 짧은 주소 — /guam/c-759a5a/.

    편집실(admin/)이 '기사 보기' 링크를 만들 때 쓴다. 긴 주소는 제목 slug 가 들어가
    바깥에서 똑같이 계산하기 어렵고(제목을 고치면 바뀌기도 한다), 이 주소는 발행 id 만
    알면 된다. 지면에서는 긴 주소로 넘긴다(redirect.html, canonical 은 긴 주소).
    """
    region = "ent" if is_ent(item) else (_SAFE_SEGMENT.sub("", item.region) or "etc")
    ident = _SAFE_SEGMENT.sub("", item.id)[:8] or "0"
    return f"/{region}/{ident}/"


def group_by_region(items: list[Item]) -> dict[str, list[Item]]:
    grouped: dict[str, list[Item]] = {}
    for item in items:
        grouped.setdefault(item.region, []).append(item)
    return grouped


def split_panel(items: list[Item]) -> tuple[list[Item], list[Item]]:
    """A등급(사실 데이터)은 상단 패널로, 나머지는 기사 목록으로.

    지면은 14일치를 담으므로 A등급도 날짜별로 쌓인다. 그대로 걸면 지역면 머리에
    환율·날씨가 2주치 줄줄이 붙는다(2026-10-28 사장님: "지역면 환율도 오늘 것만").
    가장 최근 날짜 것만, 같은 항목은 한 번만 건다. 홈 데이터 띠와 같은 규칙이다.
    """
    panel = [i for i in items if i.grade == "A"]
    if panel:
        latest = max((i.published_at or "")[:10] for i in panel)
        seen: set = set()
        panel = [i for i in panel if (i.published_at or "")[:10] == latest
                 and not (i.title in seen or seen.add(i.title))]
    articles = [i for i in items if i.grade != "A"]
    return panel, articles


_OUT_DIR = ""      # render_site 가 설정한다. _write 한 곳에서만 쓴다.
ANALYTICS: dict = {}


def _page_url(path: str) -> str:
    """출력 파일 경로 → 정식 주소."""
    rel = os.path.relpath(path, _OUT_DIR) if _OUT_DIR else os.path.basename(path)
    rel = rel.replace(os.sep, "/")
    if rel.endswith("index.html"):
        rel = rel[: -len("index.html")]
    return f"{SITE_URL}{BASE_PATH}/{rel}"


def _write(path: str, html: str, written: list[str]) -> None:
    """한 곳에서만 접두사를 붙인다.

    템플릿마다 필터를 걸면 새 링크를 추가할 때마다 빠뜨리게 된다.
    실제로 사진·기사·CSS 링크가 통째로 깨진 채 배포됐다.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if path.endswith(".html"):
        html = with_base(html)
        # canonical 과 og:url 은 페이지마다 달라야 한다. 템플릿은 홈 주소를
        # 기본값으로 넣고, 실제 주소는 여기서 한 번에 바로잡는다.
        url = _page_url(path)
        home = f"{SITE_URL}{BASE_PATH}/"
        if url != home:
            html = html.replace(f'rel="canonical" href="{home}"',
                                f'rel="canonical" href="{url}"')
            html = html.replace(f'property="og:url" content="{home}"',
                                f'property="og:url" content="{url}"')
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    written.append(path)


def _crumb_ld(item, urls: dict) -> str:
    """검색 결과에 경로를 보여준다 — 피플로드 › 일본 › 기사,
    연예는 피플로드 › 연예 › 영화 › 기사.

    지역면(부문면)이 기사보다 위라는 사실을 기계에게도 알린다. 색인에서
    기사와 나란히 놓이는 대신 상위 페이지로 이해된다.
    """
    base = SITE_URL + BASE_PATH
    crumbs = [{"@type": "ListItem", "position": 1, "name": SITE_NAME,
               "item": base + "/"}]
    if is_ent(item):
        cat = ent_category_of(item)
        crumbs.append({"@type": "ListItem", "position": 2,
                       "name": CHANNEL_NAMES["ent"], "item": f"{base}/ent/"})
        crumbs.append({"@type": "ListItem", "position": 3,
                       "name": ENT_TOPIC_NAMES.get(cat, cat),
                       "item": f"{base}/ent/{cat}/"})
    else:
        crumbs.append({"@type": "ListItem", "position": 2,
                       "name": REGION_NAMES.get(item.region, item.region),
                       "item": f"{base}/{item.region}/"})
    crumbs.append({"@type": "ListItem", "position": len(crumbs) + 1,
                   "name": item.title, "item": base + urls[item.id]})
    return json.dumps({
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": crumbs,
    }, ensure_ascii=False)



def _dims_attr(table: dict):
    """<img> 에 넣을 width/height 속성. 모르는 사진이면 빈 문자열."""
    from markupsafe import Markup

    def dims(photo: str):
        wh = table.get(photo or "")
        return Markup(f' width="{wh[0]}" height="{wh[1]}"') if wh else Markup("")
    return dims


def _article_ld(item, urls: dict) -> str:
    """기사 구조화 데이터. 검색엔진과 AI 가 읽는다."""
    data = {
        "@context": "https://schema.org",
        "@type": "NewsArticle",
        "headline": (item.title or "").replace("[샘플] ", ""),
        "datePublished": item.published_at,
        "dateModified": item.published_at,
        "inLanguage": "ko",
        "url": f"{SITE_URL}{BASE_PATH}{urls.get(item.id, '/')}",
        "publisher": {"@type": "NewsMediaOrganization", "name": SITE_NAME,
                      "logo": {"@type": "ImageObject", "url": f"{SITE_URL}{BASE_PATH}/logo.png",
                               "width": 600, "height": 60}},
        "author": {"@type": "Organization", "name": item.source_name or SITE_NAME},
    }
    if item.summary:
        data["description"] = item.summary
    # 검색엔진에 지면(부문)을 알린다. 문화 전문매체로 심사받을 때 기사가 어느
    # 영역인지 기계가 읽을 수 있어야 한다.
    if is_ent(item):
        data["articleSection"] = ENT_TOPIC_NAMES.get(ent_category_of(item), CHANNEL_NAMES["ent"])
    else:
        data["articleSection"] = TOPIC_NAMES.get(topic_of(item), "여행")
    if getattr(item, "title_orig", None):
        data["alternativeHeadline"] = item.title_orig
    # 리치결과는 1200×630 JPG 를 원한다. 없으면 기본 카드라도 넣는다 — image 가
    # 아예 빠지면 톱스토리 대상이 안 된다(2026-09-09 점검).
    data["image"] = (f"{SITE_URL}{BASE_PATH}{og_path(item.photo)}" if item.photo
                     else f"{SITE_URL}{BASE_PATH}/og-default.jpg")
    return json.dumps(data, ensure_ascii=False)


def render_site(items: list[Item], out_dir: str, today: str) -> list[str]:
    global _OUT_DIR, ANALYTICS
    ANALYTICS = load_analytics()
    _OUT_DIR = out_dir
    # 승인된 사진만 붙는다. 매니페스트가 없으면 조용히 사진 없이 간다.
    # 발행한 숏폼. static/video 의 .json 을 읽어 가장 최근 것을 홈에 건다.
    # 영상은 우리가 직접 만든 것이라 지면에 올려도 남의 것이 아니다.
    video = load_video() if HOME["show_video"] else None

    # 제목 꼬리의 " - 매체명" 을 지면·피드·색인 어디서나 같이 뗀다.
    for it in items:
        it.title = strip_outlet_suffix(it.title, getattr(it, "source_name", "") or "")
        it.source_name = outlet_or_domain(getattr(it, "source_name", "") or "",
                                          getattr(it, "source_url", "") or "")
        # 요약·본문이 깨져 왔으면(EUC-KR 오독 "�ֹν� �Ѽ���") 비운다. 지어낼 수 없고,
        # 깨진 글자를 meta description 과 주간 소식 묶음에 그대로 내보내고 있었다.
        for field in ("summary", "body_md"):
            if "\ufffd" in (getattr(it, field, "") or ""):
                setattr(it, field, "")

    # 지역과 무관한 외신 잡보는 지면 목록에서 뺀다. 코타 지면에 프랑스 미술관
    # 도난이, 베트남 지면에 마이애미 활주로 사고가 실려 있었다(2026-09-09).
    # 기사 페이지는 그대로 만든다 — 이미 나간 주소를 없애면 죽은 링크가 된다.
    def listed_only(rows):
        # 편집실에서 내린 기사(hidden)도 뺀다. 기사 쪽 자체도 만들지 않는다(build.on_site).
        return [i for i in rows if not getattr(i, "off_topic", False) and not getattr(i, "hidden", False)]

    def travel_only(rows):
        return [i for i in rows if not is_ent(i)]

    # 도시별 묶음. 푸터 링크가 모든 페이지에 들어가므로 common 보다 먼저 만든다.
    # 연예 기사는 도시 이름이 나와도("도쿄돔 콘서트") 도시 여행면에 넣지 않는다.
    by_city = group_by_city(travel_only(listed_only(items)))

    # 서명. 사람 이름을 지어내지 않고 부서로 나눈다.
    for item in items:
        item.source_name = byline_for(item)

    # AI 이미지(/img/ai/)는 발행 작업이 받아 구운 뒤에야 파일이 생긴다. 아직 없으면 사진
    # 자리를 비워 두고 아래 지역 사진 배정을 받게 한다 — 깨진 그림을 걸지 않는다.
    from src.render.ai_images import exists as ai_exists, is_ai
    for item in items:
        if is_ai(item.photo) and not ai_exists(item.photo):
            item.photo = None
    manifest = load_manifest()
    credits = photo_credits(manifest) if manifest else {}
    if manifest:
        # 지역면 단위로 배정한다. 한 화면에 같은 사진이 두 번 걸리지 않게.
        # 연예 기사에는 지역 사진을 자동으로 붙이지 않는다 — 괌 해변 사진이
        # 영화 개봉 기사에 붙으면 거짓 그림이 된다. 연예 사진은 편집실에서
        # 직접 찍어 올린 것(프론트매터 photo)만 쓴다.
        #
        # **사진은 우리가 쓴 기사(C)에만 붙인다.** 2026-10-08 실측: 새로 넣은 사진
        # 40장 중 29장이 10-01 전에 실린 인용(B)에 붙었다. 인용은 14일 뒤 지면에서
        # 사라지고 사진은 재사용하지 않으므로, 그 사진들은 남의 기사 요약에 일주일
        # 걸렸다가 영영 못 쓰게 된다. 인용이 잡고 있던 사진도 여기서 풀어 준다.
        by_region: dict[str, list] = {}
        for item in items:
            # 자동 데이터 글(열 지역 날씨·환율)은 괌 소속이지만 괌 기사가 아니다. 날마다
            # 괌 사진을 한 장씩 가져가 바닥냈다(2026-11-25 실측, 태국 기온 글에 괌 사진).
            if not item.photo and item.grade == "C" and not is_ent(item) \
                    and item.section != "data":
                by_region.setdefault(item.region, []).append(item)
        # 사용 이력을 이어받는다. 한 번 쓴 사진은 다시 배정되지 않는다.
        used = load_used()
        quoted = {i.id for i in items if i.grade == "B" or i.section == "data"}
        for photo in [p for p, aid in used.items() if aid in quoted]:
            del used[photo]
        for region, group in by_region.items():
            mapping = assign_photos(manifest, region, page_order(group), used)
            for item in group:
                item.photo = mapping.get(item.id) or None
        save_used(used)
    # 연예 '방송' 기사는 보도 스틸을 못 쓴다(방송사 무단 게재 금지) — 우리 카드를 그린다.
    attach_tv_cards(items, out_dir)
    # 지면 순서를 여기서 한 번 정한다. 아래의 모든 묶음(부문·지역·도시·홈)이
    # 이 순서를 물려받으므로 페이지마다 따로 정렬하지 않는다.
    # 1면에만 적용했더니 부문·지역면 첫 줄이 영문으로 채워졌다 — 하와이면은
    # 앞 아홉 건이 전부 영문이었다. 한국어로 읽는 신문에서 그건 정리가 안 된
    # 것으로 보인다.
    items = front_order(items)

    env = _env()
    written: list[str] = []
    urls = {i.id: article_url(i) for i in items}
    by_id = {i.id: i for i in items}
    listed = listed_only(items)
    grouped = group_by_region(travel_only(listed))
    ent_listed = [i for i in listed if is_ent(i)]
    by_ent = group_by_ent_topic(ent_listed)
    star_trips = load_star_trips()

    common = {
        "site_name": SITE_NAME, "site_tagline": SITE_TAGLINE,
        "site_kind": SITE_KIND,
        "site_url": SITE_URL, "region_names": REGION_NAMES, "visible_regions": VISIBLE_REGIONS,
        # 소개 글에 들어가는 목록 — 편집실에서 바꾼 지역·부문이 그대로 나가게(2026-10-30)
        "place_list": "·".join(REGION_NAMES[k] for k in VISIBLE_REGIONS if k in DESTINATIONS),
        "culture_list": ", ".join(name for _, name, _ in ENT_TOPICS),
        "travel_section_list": "·".join(name for _, name, _ in TOPICS),
        "channel_names": CHANNEL_NAMES,
        "ent_topics": ENT_TOPICS, "ent_topic_names": ENT_TOPIC_NAMES,
        "ent_count": len(ent_listed),
        "tag_of": tag_of,
        "today": today, "article_urls": urls,
        # 푸터 도시 링크. 기사가 쌓인 도시만 들어온다.
        "city_links": [(slug, CITY_NAMES[slug]) for slug in by_city],
        # 사진 캡션에 촬영지를 밝힌다. 지역 사진이라도 어느 도시인지 말해야 정직하다.
        "photo_places": photo_places(manifest) if manifest else {},
        "photo_credits": credits,
        "og_photo": (lambda ph: og_path(ph) if ph else ""),
        "dims": _dims_attr(photo_dims(manifest, [i.photo for i in items if i.photo]) if manifest else {}),
        "video": video,
        "topics": TOPICS, "topic_names": TOPIC_NAMES,
        "contact_email": CONTACT_EMAIL, "desk_duties": DESK_DUTIES,
        "staff": staff_table(),
        "legal_lines": legal_lines(),
        "youth_officer": next((s.split(" ", 1)[1] for s in legal_lines() if s.startswith("청소년보호책임자 ")), ""),
        "analytics": ANALYTICS,
        "canonical": SITE_URL + BASE_PATH + "/",
        "site_base": SITE_URL + BASE_PATH,
        "site_ld": json.dumps({
            "@context": "https://schema.org",
            "@type": "NewsMediaOrganization",
            "name": SITE_NAME,
            "alternateName": SITE_NAME_EN,
            "url": SITE_URL + BASE_PATH + "/",
            "logo": SITE_URL + BASE_PATH + "/og-default.jpg",
            "description": f"{SITE_KIND}. {SITE_TAGLINE}",
            # 자동 생성 기사가 있다는 사실을 기계도 읽을 수 있게 밝힌다.
            "publishingPrinciples": SITE_URL + BASE_PATH + "/about/",
            "email": CONTACT_EMAIL,
        }, ensure_ascii=False),
    }

    # 홈 — 국내 여행 전문지 지면 구성을 따른다.
    # 톱기사 / 오늘의 데이터 / 최신 헤드라인 띠 / 주요뉴스 / 지역면 블록
    top_by_region = {
        key: [i for i in group if i.grade != "A"][:TOP_PER_REGION]
        for key, group in grouped.items()
    }
    # 한 화면에 같은 기사가 두 번 나오지 않게 구역을 나눠 쓴다.
    # 겹쳐 썼더니 톱기사가 헤드라인 띠에 또 걸리고, 첫 화면 기사가 아래
    # 부문 블록에 다시 나왔다. 지면이 정리 안 된 것으로 보인다.
    articles = [i for i in listed if i.grade != "A"]
    # 머리기사에는 반드시 사진이 들어간다(2026-10-28 사장님: "헤드기사에는 무조건 사진이
    # 들어가야 해"). 사진 있는 기사 중 가장 최신 것을 머리로 올린다. 연예 기사는 남의
    # 사진을 쓰지 않아 대개 사진이 없으므로 사이드·헤드라인 띠로 간다. 사진 있는 기사가
    # 하나도 없을 때만 예전처럼 최신 기사를 쓴다.
    # 방송 기사의 글자 카드(/img/tv/)는 사진이 아니다. 여행이 먼저다(같은 날 "연예보단 여행
    # 먼저") — 실제 사진이 있는 여행 기사 → 실제 사진이 있는 기사 → 그림이 있는 기사 순.
    def _real_photo(i):
        return bool(i.photo) and not str(i.photo).startswith(("/img/tv/", "/img/cartoon/", "/img/ai/"))
    # 편집실 '홈 배치'에서 머리기사를 고정했으면 그것(2026-10-30). 내렸거나 지면 기간이 지나
    # 목록에 없으면 자동으로 돌아간다.
    pinned = next((i for i in articles if HOME["pinned_lead"] and i.id == HOME["pinned_lead"]), None)
    lead = (pinned
            or next((i for i in articles if _real_photo(i) and not is_ent(i)), None)
            or next((i for i in articles if _real_photo(i)), None)
            or next((i for i in articles if i.photo), articles[0] if articles else None))
    if lead is not None:
        articles = [lead] + [i for i in articles if i.id != lead.id]
    # 사이드 두 건 — 첫 화면 셋이 한 채널로만 채워지지 않게 한다. 두 축 매체인데
    # 톱·사이드가 전부 연예(또는 전부 여행)면 한쪽 사이트로 읽힌다(2026-09-25 실측:
    # 연예 기사 다섯 편을 낸 날 첫 화면 셋이 모두 연예였다). 최신순은 그 안에서 지킨다.
    rest = articles[1:]

    # ── 홈 짜임(2026-10-28 사장님: "https://www.ppss.kr/ 여기와 비슷하게 만들어줘. 여행이
    # 먼저"). PPSS 1면을 따른다 — 회색 띠 안에 넘기는 큰 기사(제목 왼쪽·사진 오른쪽)와
    # 그 아래 사진 기사 셋, 그다음 본문 두 단(왼쪽 부문 블록 · 오른쪽 사이드), 맨 아래 포토.
    # 광고 자리는 두지 않는다(상업 요소 게이트) — 사이드에는 지역·부문 길잡이를 둔다.
    # 한 화면에 같은 기사가 두 번 나오지 않게 위에서부터 차례로 덜어 쓴다.
    hero_slides = [lead] if lead is not None else []
    if lead is not None and _real_photo(lead):
        for want_ent in (False, True):
            for i in rest:
                if len(hero_slides) >= HOME["hero_count"]:
                    break
                if _real_photo(i) and is_ent(i) == want_ent and i not in hero_slides:
                    hero_slides.append(i)
    used = {i.id for i in hero_slides}
    pool = [i for i in rest if i.id not in used]
    # 띠 아래 셋 — 첫 화면이 한 채널로만 채워지지 않게 한다. 두 축 매체인데
    # 첫 화면이 전부 연예(또는 전부 여행)면 한쪽 사이트로 읽힌다(2026-09-25 실측:
    # 연예 기사 다섯 편을 낸 날 첫 화면이 모두 연예였다). 여행 둘 · 문화 하나.
    # 사진 있는 기사를 앞에 세운다 — PPSS 처럼 셋 다 그림이 있는 판이 되게.
    sub_leads: list = []
    if lead is not None:
        def _pic_first(rows):
            return [i for i in rows if i.photo] + [i for i in rows if not i.photo]
        # 여행 둘 · 문화 하나 — 머리가 어느 채널이든(여행이 먼저, 2026-10-28)
        travel = _pic_first([i for i in pool if not is_ent(i)])
        culture = _pic_first([i for i in pool if is_ent(i)])
        sub_leads = travel[:2] + culture[:1]
        if len(sub_leads) < 3:
            sub_leads += [i for i in pool if i not in sub_leads][:3 - len(sub_leads)]
    shown = used | {i.id for i in sub_leads}

    # 부문 페이지는 그 부문 전체를 보여준다 — 통계·리포트에는 환율·날씨가
    # 있어야 한다. 홈의 부문 블록만 따로 추린다.
    by_topic = group_by_topic(listed)

    def _photo_first(rows):
        """블록 머리에는 사진 있는 기사를 세운다. 없으면 그대로."""
        k = next((n for n, i in enumerate(rows) if i.photo), None)
        return rows if not k else [rows[k]] + rows[:k] + rows[k + 1:]

    # 여행 부문 블록 — 머리 하나 + 오른쪽 목록 넷 + 아래 두 줄 목록 여섯.
    # 위에 안 나온 것으로만 채운다. 남는 게 없으면 그 블록은 내보내지 않는다.
    # 환율·날씨(A)는 데이터 띠가 맡으므로 여기서 뺀다.
    home_topics: dict = {}
    for tid, got in by_topic.items():
        rows = _photo_first([i for i in got if i.grade != "A" and i.id not in shown])[:HOME["travel_block_size"]]
        home_topics[tid] = rows
        shown |= {i.id for i in rows}
    # 문화 톱 — 여행 블록 다음. 부문 가리지 않고 최신 여섯 건(3×2 사진 판).
    ent_top = [i for i in ent_listed if i.id not in shown][:HOME["culture_grid"]]
    shown |= {i.id for i in ent_top}
    # 문화 부문 블록 — 머리 하나 + 목록 넷. 위에 안 나온 것만, 없으면 블록을 안 그린다.
    home_ent: dict = {}
    for tid, got in by_ent.items():
        rows = _photo_first([i for i in got if i.id not in shown])[:HOME["culture_block_size"]]
        home_ent[tid] = rows
        shown |= {i.id for i in rows}
    # 최신 기사 — 위에 안 나온 것 열 건, 여행 먼저. "많이 본 뉴스"가 아니다(아래 주석).
    _left = [i for i in articles if i.id not in shown]
    headlines = ([i for i in _left if not is_ent(i)] + [i for i in _left if is_ent(i)])[:HOME["latest_count"]]

    # 포토 — 우리가 찍은 사진을 한 줄로. 기사가 아니라 사진을 건다: 캡션은 찍은 곳,
    # 누르면 그 지역면으로 간다. 기사 제목을 달면 위에 실린 기사가 한 화면에 또 나온다.
    # 이 화면에 이미 그림으로 나온 사진도 뺀다.
    on_page = hero_slides + sub_leads + headlines + ent_top
    on_page += [i for rows in list(home_topics.values()) + list(home_ent.values()) for i in rows]
    seen_photos = {i.photo for i in on_page if i.photo}
    places = photo_places(manifest) if manifest else {}
    photo_strip = []
    for i in listed:
        # '직접 찍은 사진' 줄이다 — 자유 이용 사진(위키미디어 공용)은 넣지 않는다
        if (_real_photo(i) and not is_ent(i) and i.photo not in seen_photos
                and i.photo not in credits and i.region in REGION_NAMES):
            seen_photos.add(i.photo)
            photo_strip.append({"src": i.photo, "region": i.region,
                                "place": places.get(i.photo) or REGION_NAMES[i.region]})
        if len(photo_strip) >= HOME["photo_row"]:
            break
    # 사이드 길잡이 — 지역면과 문화 부문. 기사 수는 지면(14일)에 실린 수 그대로.
    side_regions = sorted(
        ((k, REGION_NAMES[k], sum(1 for i in v if i.grade != "A"))
         for k, v in grouped.items()
         if k in VISIBLE_REGIONS and any(i.grade != "A" for i in v)),
        key=lambda r: -r[2])
    side_ent = [(tid, name, len(by_ent.get(tid, []))) for tid, name, _ in ENT_TOPICS]

    # "많이 본 뉴스" 자리에는 조회수를 쓰지 않는다 — 우리는 그 숫자가 없고,
    # 없는 숫자로 순위를 만들면 그건 지어낸 것이다. 대신 우리가 실제로 가진
    # 사실 데이터(환율·날씨)를 놓는다.
    data_panel = []
    for key, name in ((k, REGION_NAMES[k]) for k in VISIBLE_REGIONS if HOME["show_data_strip"]):
        # 지면은 14일치를 담으므로 A등급(환율·날씨)도 날짜별로 쌓인다.
        # 그대로 늘어놓으면 한 줄에 "1 USD 1,361원 … 1 USD 1,377원" 처럼
        # 이틀치 환율이 나란히 걸린다. 가장 최근 날짜 것만 쓴다.
        rows = [i for i in grouped.get(key, []) if i.grade == "A"]
        if rows:
            latest = max(i.published_at[:10] for i in rows)
            rows = [i for i in rows if i.published_at[:10] == latest]
        facts = []
        for row in rows:
            fact = compact_fact(row.summary)
            if fact and fact not in facts:
                facts.append(fact)
        if facts:
            data_panel.append({"region": key, "name": name, "facts": facts})

    _write(
        os.path.join(out_dir, "index.html"),
        env.get_template("index.html").render(
            counts={k: len(v) for k, v in grouped.items()},
            top_by_region=top_by_region, lead=lead, sub_leads=sub_leads,
            hero_slides=hero_slides, photo_strip=photo_strip if HOME["show_photo_row"] else [],
            home_order=HOME["order"],
            side_regions=side_regions, side_ent=side_ent,
            data_panel=data_panel, by_topic=home_topics, by_ent=home_ent,
            ent_top=ent_top,
            lead_topic=topic_of(lead) if lead else '',
            lead_tag=tag_of(lead) if lead else None,
            headlines=headlines, **common),
        written,
    )

    # 지역 페이지 — 소식이 없는 지역도 만든다. 링크가 깨지면 안 된다.
    for key, name in REGION_NAMES.items():
        panel, articles = split_panel(grouped.get(key, []))
        _write(
            os.path.join(out_dir, key, "index.html"),
            env.get_template("region.html").render(
                region_key=key, region_name=name, panel=panel,
                articles=articles, product_link=product_link_for(key),
                desk=f"{BEATS.get(key, GENERAL_REPORTER)} 기자", **common),
            written,
        )

    # 여행 허브 — /travel/. 네비의 '여행' 글자가 가리키는 곳. 지역면 열 곳과
    # 여행 부문으로 가는 입구이고, 최근 여행 기사를 함께 보여준다.
    _write(
        os.path.join(out_dir, "travel", "index.html"),
        env.get_template("channel.html").render(
            channel_key="travel", channel_name=CHANNEL_NAMES["travel"],
            channel_desc=(_sc.CONFIG["channels"]["travel"].get("desc")
                          or "·".join(REGION_NAMES[k] for k in VISIBLE_REGIONS if k in DESTINATIONS)
                          + "의 여행 소식. 지역면과 부문으로 나눠 매일 냅니다."),
            sections=[(f"/{tid}/", name, desc) for tid, name, desc in TOPICS],
            places=[(f"/{key}/", REGION_NAMES[key]) for key in VISIBLE_REGIONS],
            items=[i for i in travel_only(listed) if i.grade != "A"][:24],
            star_trips=[], **common),
        written,
    )

    # 연예 채널 — /ent/ 와 부문 페이지. 기사가 0건이어도 쪽은 만든다.
    # 네비에서 가리키는 주소가 404 면 안 된다. 빈 쪽은 "아직 없다"고 말한다.
    _write(
        os.path.join(out_dir, "ent", "index.html"),
        env.get_template("channel.html").render(
            channel_key="ent", channel_name=CHANNEL_NAMES["ent"],
            channel_desc=(_sc.CONFIG["channels"]["ent"].get("desc")
                          or ", ".join(name for _, name, _ in ENT_TOPICS) + ". "
                          "소속사·배급사·방송사·제작사 발표와 현장 취재로 씁니다. "
                          "사진은 저희가 직접 찍은 것만 씁니다."),
            sections=[(f"/ent/{tid}/", name, desc) for tid, name, desc in ENT_TOPICS],
            places=[], items=ent_listed[:24], star_trips=[], **common),
        written,
    )
    for topic_id, topic_name, topic_desc in ENT_TOPICS:
        _write(
            os.path.join(out_dir, "ent", topic_id, "index.html"),
            env.get_template("section.html").render(
                section_title=f"{topic_name}", section_desc=topic_desc,
                section_kicker=CHANNEL_NAMES["ent"],
                items=by_ent[topic_id], desk=ENT_DESK,
                star_trips=star_trips if topic_id == STARTRIP else [],
                **common),
            written,
        )

    # 항공 모음 — 지역을 가로지른다. 예약 결정에 직접 쓰는 정보라 따로 모은다.
    # 부문 페이지. 지역면만으로 나누면 목적지 디렉터리로 보인다 —
    # 국내 여행 전문지는 전부 편집 축으로 나눈다.
    for topic_id, topic_name, topic_desc in TOPICS:
        _write(
            os.path.join(out_dir, topic_id, "index.html"),
            env.get_template("section.html").render(
                section_title=topic_name, section_desc=topic_desc,
                items=by_topic[topic_id], **common),
            written,
        )

    # 옛 부문 주소. 2026-09-25 부문을 합치면서 /issue/ /world/ /policy/ /people/ 과
    # /ent/drama/ /ent/star/ 가 사라졌다. 이미 색인되고 공유된 주소라 죽이지 않고
    # 새 부문으로 넘긴다(meta refresh + canonical). 사이트맵에는 넣지 않는다.
    for old, new in TOPIC_ALIASES.items():
        _write(os.path.join(out_dir, old, "index.html"),
               env.get_template("redirect.html").render(
                   target=f"/{new}/", target_name=TOPIC_NAMES[new], **common), written)
    for old, new in ENT_ALIASES.items():
        _write(os.path.join(out_dir, "ent", old, "index.html"),
               env.get_template("redirect.html").render(
                   target=f"/ent/{new}/", target_name=ENT_TOPIC_NAMES[new], **common), written)

    # 제목을 고친 기사의 옛 주소. 주소는 제목에서 나오므로 제목을 바꾸면 주소도 바뀐다.
    # 이미 공유·색인된 옛 주소가 죽지 않게 새 주소로 넘긴다(data/moved_urls.json:
    # {"옛 경로": "기사 id"}). 2026-10-19 매체 인용 문구를 걷어내며 제목 5개를 고쳤다.
    by_id = {i.id: i for i in items}
    for old_path, item_id in load_moved_urls().items():
        target = urls.get(item_id)
        if not target or target == old_path or item_id not in by_id:
            continue
        seg = old_path.strip("/")
        if not seg or ".." in seg.split("/"):
            continue
        _write(os.path.join(out_dir, seg, "index.html"),
               env.get_template("redirect.html").render(
                   target=target, target_name=by_id[item_id].title, moved_article=True, **common), written)

    # 도시 페이지 — /city/tokyo/ 같은 주소.
    # 지역면(일본)만으로는 "오사카 항공권" 검색을 받지 못한다. 사람들은
    # 나라가 아니라 도시로 검색한다. 기사가 MIN_ARTICLES 미만인 도시는
    # cities.group_by_city 가 아예 돌려주지 않는다 — 얇은 페이지를 안 만든다.
    for slug, city_items in by_city.items():
        name = CITY_NAMES[slug]
        region = CITY_REGION[slug]
        _write(
            os.path.join(out_dir, "city", slug, "index.html"),
            env.get_template("section.html").render(
                section_title=f"{name} 여행뉴스",
                section_desc=(
                    f"{name} 항공 노선·호텔·현지 소식을 모았습니다. "
                    f"{REGION_NAMES.get(region, region)} 지역면에서 "
                    f"{name} 관련 기사만 추렸습니다."),
                items=city_items, **common),
            written,
        )

    # 매체 소개 — 우리 봇의 User-Agent 가 이 주소를 가리키므로 반드시 존재해야 한다.
    _write(
        os.path.join(out_dir, "about", "index.html"),
        env.get_template("about.html").render(**common),
        written,
    )

    # 국내 여행 전문지 8곳을 전수 조사한 결과, 아래 넷은 8곳 중 7~8곳이
    # 갖춘 사실상의 규범이었다. 매체로 보이려면 있어야 한다.
    for slug, template in (("contact", "contact.html"),
                           ("privacy", "privacy.html"),
                           ("youth", "youth.html"),
                           ("search", "search.html"),
                           ("subscribe", "subscribe.html"),
                           ("ethics", "ethics.html")):
        _write(
            os.path.join(out_dir, slug, "index.html"),
            env.get_template(template).render(**common),
            written,
        )

    # 검색은 8/8 이 갖추고 있다. 정적 사이트라 서버가 없으므로 색인을 내려
    # 브라우저에서 찾는다. 색인에는 제목·지역·부문만 넣는다 — 본문을 넣으면
    # 남의 기사 요약을 통째로 배포하는 셈이 된다.
    # k 는 꼬리표 링크의 경로 조각이다 — 여행은 "guam", 연예는 "ent/movie".
    index = [{"t": i.title, "u": urls[i.id],
              "k": tag_of(i)["href"].strip("/"),
              "r": tag_of(i)["label"],
              "g": i.grade, "d": i.published_at[:10]}
             for i in listed if i.grade != "A"]
    _write(os.path.join(out_dir, "search.json"),
           json.dumps(index, ensure_ascii=False, separators=(",", ":")), written)

    # 기사 페이지 — A등급은 패널에만 나오므로 개별 페이지를 만들지 않는다.
    #
    # 우리 기사끼리 잇는 링크를 함께 낸다. 지금까지 기사 페이지에서 다른
    # 기사로 가는 길이 네비와 푸터뿐이었다. 읽던 사람은 여기서 나가고,
    # 크롤러는 개별 기사를 사이트맵으로만 만난다. 둘 다 손해다.
    for item in items:
        if item.grade == "A":
            continue
        related = [by_id[r] for r in item.related if r in by_id]

        # 목록·색인에서 뺀 기사(off_topic — 지역과 무관하거나 숨긴 것)는 여기서도 뺀다.
        # 2026-09-25 실측: 숨긴 베트남 번역 기사가 영화 기사 아래 '더 보기'에 그대로 걸렸다.
        pool = [i for i in listed
                if i.id != item.id and i.grade != "A"
                and i.id not in {r.id for r in related}]
        if is_ent(item):
            # 연예 기사는 같은 부문 → 없으면 연예 전체. 지역·도시·환율은 없다.
            cat = ent_category_of(item)
            more = [i for i in pool if is_ent(i) and ent_category_of(i) == cat]
            more_label = ENT_TOPIC_NAMES.get(cat, cat)
            more_link = f"/ent/{cat}/"
            if len(more) < 4:
                seen_ids = {i.id for i in more}
                more += [i for i in pool if is_ent(i) and i.id not in seen_ids]
                more_label, more_link = CHANNEL_NAMES["ent"], "/ent/"
            more = more[:5]
            facts = []
        else:
            # 같은 도시 → 없으면 같은 지역. 도시가 더 가까운 맥락이다.
            pool = [i for i in pool if not is_ent(i)]
            mine = cities_of(item)
            more = [i for i in pool if mine and set(cities_of(i)) & set(mine)]
            more_label = (CITY_NAMES[mine[0]] if mine and mine[0] in CITY_NAMES
                          else REGION_NAMES.get(item.region, item.region))
            more_link = (f"/city/{mine[0]}/" if mine and mine[0] in by_city
                         else f"/{item.region}/")
            if len(more) < 4:
                seen_ids = {i.id for i in more}
                more += [i for i in pool
                         if i.region == item.region and i.id not in seen_ids]
                more_label = REGION_NAMES.get(item.region, item.region)
                more_link = f"/{item.region}/"
            more = more[:5]

            # 그 지역의 오늘 값. 우리가 만든 사실이라 기사에 붙여도 남의 것이 아니고,
            # 여행 기사를 읽는 사람에게 실제로 쓸모가 있다.
            facts = next((row["facts"] for row in data_panel
                          if row["region"] == item.region), [])

        _write(
            os.path.join(out_dir, urls[item.id].strip("/"), "index.html"),
            env.get_template("article.html").render(
                item=item, related=related, more=more,
                source_label=source_label(item),
                more_label=more_label, more_link=more_link, facts=facts,
                maps=article_maps(item),
                article_ld=_article_ld(item, urls),
                crumb_ld=_crumb_ld(item, urls),
                region_name=tag_of(item)["label"],
                tag=tag_of(item),
                product_link=product_link_for(item.region) if not is_ent(item) else "",
                og_fallback=og_fallback_for(item),
                # 공유 버튼이 홈이 아니라 이 기사를 가리키게. 기사 1,093쪽 전부
                # 홈 주소를 공유하고 있었다(2026-09-25 실측).
                **{**common, "canonical": SITE_URL + BASE_PATH + urls[item.id]}),
            written,
        )
        # 짧은 주소(/지역/발행id/) — 편집실의 '기사 보기'가 여기로 온다. 사이트맵에는 안 넣는다.
        short = short_url(item)
        if short != urls[item.id]:
            _write(os.path.join(out_dir, short.strip("/"), "index.html"),
                   env.get_template("redirect.html").render(
                       target=urls[item.id], target_name=item.title, short_link=True, **common), written)

    _write(
        os.path.join(out_dir, "404.html"),
        env.get_template("404.html").render(**common),
        written,
    )

    # 파비콘·기본 OG 이미지·IndexNow 키
    # indexnow.txt 는 검색엔진이 "이 키를 쓰는 게 정말 이 사이트인가"를 확인하러
    # 온다. 루트에 없으면 통지가 전부 거부된다.
    # 연예 부문 공유 카드(og-ent-*.jpg)도 같이. 카드를 만들고 복사 목록에 안 넣어
    # 라이브에서 og:image 가 404 였다(2026-09-26 실측).
    brand_files = ["favicon.svg", "og-default.jpg", "logo.png", "indexnow.txt", ".htaccess"]
    brand_files += sorted(os.path.basename(f) for f in glob.glob(os.path.join("static", "og-ent-*.jpg")))
    for name in brand_files:
        src = os.path.join("static", name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(out_dir, name))

    # 발행용 영상. 인스타그램은 파일을 올려받지 않고 **공개 URL 을 읽어간다**
    # (Graph API: media_type=REELS + video_url → 컨테이너 → media_publish).
    # 우리 사이트가 그 주소를 준다. 색인 대상은 아니지만 누구나 받을 수 있어야
    # 한다 — 인스타 서버가 로그인 없이 가져간다.
    from src.render.cartoons import copy_cartoons
    copy_cartoons(out_dir)
    from src.render.ai_images import copy_ai_images
    copy_ai_images(out_dir, photos=[i.photo for i in items if i.photo])
    video_src = os.path.join("static", "video")
    if os.path.isdir(video_src):
        video_dst = os.path.join(out_dir, "video")
        shutil.rmtree(video_dst, ignore_errors=True)
        shutil.copytree(video_src, video_dst)
        written.append(video_dst)

    # 편집실(CMS). 색인은 막는다 — 검색 결과에 나올 이유가 없다.
    admin_src = os.path.join("static", "admin")
    if os.path.isdir(admin_src):
        admin_dst = os.path.join(out_dir, "admin")
        shutil.rmtree(admin_dst, ignore_errors=True)
        shutil.copytree(admin_src, admin_dst)
        written.append(admin_dst)

    copied = copy_into(out_dir, photos=[i.photo for i in items if i.photo])

    # 공유 카드. 사진마다 1200×630 JPG. 카톡은 webp 카드를 안 그린다.

    if manifest:

        render_og_images(manifest, out_dir, [i.photo for i in items if i.photo])
    if copied:
        print(f"  사진 {copied}장 복사 → {out_dir}/img/")

    return written
