"""추가 트렌드 분석: 블루오션 게임, 유튜브 키워드, 신작 선점, 시간대 분석."""
import concurrent.futures as futures
import datetime as dt
import re
import statistics
import urllib.error
import urllib.parse as url
from collections import defaultdict

from radar import CH, KST, ROOT, STORE, YT, card, fetch, short, youtube_key

SLOT_HOURS = (1, 13, 17, 21)
STOPWORDS = set("""shorts short 쇼츠 영상 official mv m/v video 공식 the and for with feat ft vs 오늘 진짜
이거 이건 그냥 너무 정말 우리 하는 하기 했다 합니다 있는 없는 이번 처음 최초 full ver version live 라이브
episode ep 1화 2화 eng sub kor 한글 자막 4k hd official_video 하이라이트 highlight 모음 풀버전 클립""".split())
TAB_ORDER = {"치지직": 0, "유튜브": 1, "게임·할인": 3}


def slot_hour(when):
    """수집 시각을 가장 가까운 수집 시간대(1·13·17·21시)로 묶어요."""
    h = when.hour + when.minute / 60
    return min(SLOT_HOURS, key=lambda s: min(abs(h - s), 24 - abs(h - s)))


def compact_categories(cats):
    return {k: dict(name=v["name"], viewers=v["viewers"], count=v["count"], game=v["game"], link=v["link"])
            for k, v in cats.items()}


# ---------------------------------------------------------------- 블루오션 게임
def blue_candidates(cats):
    games = [(k, c) for k, c in cats.items() if c["game"] and c["count"] >= 2]
    if len(games) < 5:
        return [], 0
    median = statistics.median(c["viewers"] / c["count"] for _, c in games)
    picks = [(c["viewers"] / c["count"], k, c) for k, c in games
             if 3 <= c["count"] <= 20 and c["viewers"] >= 100 and c["viewers"] / c["count"] >= median * 1.3]
    return sorted(picks, key=lambda x: -x[0]), median


def blue_details(cats, limit=8):
    """블루오션 상위 게임의 현재 방송자: 팔로워, 시청자, 방송 경과 시간."""
    picks, _ = blue_candidates(cats)
    v2 = CH.replace("/v1/", "/v2/")
    lives = {}
    for _, key, _ in picks[:limit]:
        try:
            data = fetch(v2 + "categories/" + url.quote(key, safe="/") + "/lives", size=20)["content"]["data"]
        except Exception:
            continue
        lives[key] = [dict(id=x["channel"]["channelId"], name=x["channel"].get("channelName", ""),
                           viewers=int(x.get("concurrentUserCount") or 0), open=x.get("openDate") or "")
                      for x in data if (x.get("channel") or {}).get("channelId")]
    ids = sorted({x["id"] for rows in lives.values() for x in rows})
    def follower(cid):
        try:
            return int(fetch(CH + "channels/" + cid)["content"].get("followerCount") or 0)
        except Exception:
            return None
    with futures.ThreadPoolExecutor(max_workers=6) as pool:
        followers = dict(zip(ids, pool.map(follower, ids)))
    for rows in lives.values():
        for x in rows:
            x["followers"] = followers.get(x["id"])
    return lives


def _elapsed(open_text, stamp):
    try:
        start = dt.datetime.fromisoformat(open_text).replace(tzinfo=KST)
        return max(0, (dt.datetime.fromisoformat(stamp) - start).total_seconds() / 3600)
    except (TypeError, ValueError):
        return None


def blue_ocean(cats, details=None, stamp=None):
    picks, median = blue_candidates(cats)
    details = details or {}
    rows = []
    for avg, key, c in picks:
        detail = (f'방송당 평균 {avg:,.0f}명 (전체 게임 중앙값 {median:,.0f}명의 {avg/median:.1f}배) · '
                  f'방송 {c["count"]}개 · 동시 시청 {c["viewers"]:,}명')
        lives = details.get(key) or []
        if lives:
            fol = [x["followers"] for x in lives if x.get("followers") is not None]
            hrs = [h for h in (_elapsed(x["open"], stamp) for x in lives) if h is not None] if stamp else []
            views = [x["viewers"] for x in lives]
            if fol:
                detail += f" · 방송자 팔로워 중앙값 {statistics.median(fol):,.0f}명 (최소 {min(fol):,} ~ 최대 {max(fol):,})"
            detail += f" · 시청자 중앙값 {statistics.median(views):,.0f}명"
            if hrs:
                detail += f" · 방송 경과 중앙값 {statistics.median(hrs):.1f}시간"
            total = sum(views) or 1
            top = sorted(lives, key=lambda x: -x["viewers"])
            if top[0]["viewers"] / total >= 0.5:
                detail += f" · 1위 채널이 시청자의 {100*top[0]['viewers']/total:.0f}%"
            names = []
            for x in top[:3]:
                h = _elapsed(x["open"], stamp) if stamp else None
                bits = [f"팔로워 {x['followers']:,}" if x.get("followers") is not None else "", f"시청 {x['viewers']:,}",
                        f"{h:.1f}시간째" if h is not None else ""]
                names.append(f"{x['name']}(" + "·".join(b for b in bits if b) + ")")
            detail += " · 상위: " + ", ".join(names)
        rows.append(card(c["name"], detail, c["link"]))
    return rows


# ---------------------------------------------------------------- 시간대 분석
def time_slots(slots, cats):
    """slots: [(day, hour, payload)] 최근 7일. 게임별로 시간대마다 방송당 시청자 중앙값을 비교해요."""
    table = defaultdict(lambda: defaultdict(list))
    for _, hour, payload in slots:
        for key, c in payload.items():
            if c.get("game") and c["count"]:
                table[key][hour].append((c["viewers"] / c["count"], c["count"]))
    rows = []
    top = sorted((k for k, c in cats.items() if c["game"]), key=lambda k: -cats[k]["viewers"])
    for key in top:
        hours = table.get(key, {})
        if len(hours) < 2:
            continue
        stats = {h: (statistics.median(a for a, _ in v), statistics.median(n for _, n in v), len(v))
                 for h, v in hours.items()}
        best = max(stats, key=lambda h: stats[h][0])
        parts = [f'{h}시 방송당 {stats[h][0]:,.0f}명·방송 {stats[h][1]:g}개' for h in sorted(stats, key=lambda h: (h - 5) % 24)]
        rows.append(card(f'{cats[key]["name"]} → {best}시 추천', " / ".join(parts), cats[key]["link"]))
        if len(rows) >= 15:
            break
    return rows


# ---------------------------------------------------------------- 유튜브 키워드·패턴
def _rate(v, stamp):
    hours = (dt.datetime.fromisoformat(stamp) - dt.datetime.fromisoformat(v["published"].replace("Z", "+00:00"))).total_seconds() / 3600
    return v["views"] / max(1, hours)


def youtube_keywords(videos, stamp):
    sample = {i: v for i, v in videos.items() if v["groups"] and v["groups"] != ["음악"] and v.get("korean") is not False}
    seen = defaultdict(lambda: dict(channels=set(), videos=set(), rate=0.0, label=""))
    for i, v in sample.items():
        rate = _rate(v, stamp)
        words = {}
        for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", v["title"]):
            words.setdefault(short(w), w)
        for t in v.get("tags", []):
            if 2 <= len(t) <= 20:
                words.setdefault(short(t), t)
        for k, label in words.items():
            if len(k) < 2 or k in STOPWORDS or k.isdigit():
                continue
            b = seen[k]
            b["label"] = b["label"] or label
            b["channels"].add(v["channel"])
            if i not in b["videos"]:
                b["videos"].add(i)
                b["rate"] += rate
    ranked = sorted((b for b in seen.values() if len(b["channels"]) >= 2),
                    key=lambda b: (-len(b["channels"]), -b["rate"]))
    return [card(b["label"], f'서로 다른 채널 {len(b["channels"])}곳 · 영상 {len(b["videos"])}개 · 합산 시간당 {b["rate"]:,.0f}회',
                 "https://www.youtube.com/results?" + url.urlencode({"search_query": b["label"]})) for b in ranked]


# ---------------------------------------------------------------- 신작 선점
def new_games(catalog, cats, videos):
    chzzk = {short(c["name"]): c for c in cats.values() if c["game"]}
    titles = [short(v["title"]) + " " + " ".join(short(t) for t in v.get("tags", []))
              for v in videos.values() if "게임" in v.get("groups", [])]
    rows = []
    for i, g in catalog.items():
        kinds = g.get("groups") or []
        if not ({"new_releases", "coming_soon"} & set(kinds)):
            continue
        name = short(g["name"])
        if len(name) < 2:
            continue
        live = chzzk.get(name) or next((c for k, c in chzzk.items() if len(k) >= 4 and (k in name or name in k)), None)
        if live and live["count"] > 3:
            continue
        mentions = sum(name in t for t in titles) if len(name) >= 3 else 0
        label = "출시 예정" if "coming_soon" in kinds else "신작"
        parts = [label]
        parts.append(f'치지직 방송 {live["count"]}개 · 동시 시청 {live["viewers"]:,}명' if live else "치지직 상위 카테고리에 없음 (방송 거의 없음)")
        if mentions:
            parts.append(f"유튜브 게임 표본 {mentions}개에서 언급")
        if g.get("discount"):
            parts.append(f'{g["discount"]}% 할인')
        score = mentions * 10 + (5 if label == "신작" else 0) + (0 if live else 2)
        rows.append((score, card(g["name"], " · ".join(parts), STORE + "app/" + i + "/")))
    return [x for _, x in sorted(rows, key=lambda x: -x[0])]


# ---------------------------------------------------------------- 패널 조립
def extra_panels(state, history, slots):
    panels = []
    def section(tab, title, note, rows, source):
        panels.append(dict(tab=tab, title=title, note=note, rows=rows[:15], source=source))
    cats = state["치지직"]["data"] or {}
    videos = state["유튜브"]["data"] or {}
    stamp = state["유튜브"]["time"]
    blue = state.get("블루오션") or {}
    same_run = blue.get("time") and blue.get("time")[:13] == (state["치지직"]["time"] or "")[:13]
    section("치지직", "블루오션 게임", "방송 3~20개인 게임 중 방송당 평균 시청자가 전체 게임 중앙값의 1.3배 이상인 곳이에요. 상위 8개 게임은 지금 방송 중인 채널의 팔로워·시청자·방송 경과 시간을 함께 보여줘요. 1위 채널 비중이 크면 대형 채널 효과일 수 있어요.",
            blue_ocean(cats, blue.get("data") if same_run else None, state["치지직"]["time"]), "치지직 + 블루오션")
    import chzzk_growth
    panels.extend(chzzk_growth.panels(state, history))
    section("치지직", "시간대별 추천", "하루 4번(1·13·17·21시) 수집한 최근 7일 기록으로 게임별 방송당 시청자 중앙값을 비교해요. 매일자동수집을 다시 실행해야 4번 수집이 시작되고, 2개 시간대 이상 기록이 쌓인 게임만 나와요.",
            time_slots(slots, cats), "치지직")
    if videos and stamp:
        import youtube_insights
        panels.extend(youtube_insights.panels(videos, stamp))
        section("유튜브", "유튜브 급상승 키워드", "한국어 영상(음악 차트 제외)의 제목·태그에서 2개 이상 채널이 함께 쓴 단어를 채널 수, 시간당 조회 합 순으로 정렬했어요.",
                youtube_keywords(videos, stamp), "유튜브")
    section("게임·할인", "신작 게임 선점 기회", "Steam 한국 신작·출시 예정 목록 중 치지직 방송이 3개 이하인 게임이에요. 유튜브 언급이 있는 게임을 먼저 보여줘요. 게임명 표기가 달라 매칭이 빠질 수 있어요.",
            new_games(state["스팀"]["data"] or {}, cats, videos), "스팀")
    return panels


def order_panels(panels):
    return sorted(panels, key=lambda p: (TAB_ORDER.get(p["tab"], 9), p.get("rank", 1)))
