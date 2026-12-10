"""치지직 홈 '팔로워 N명 돌파' 코너 채널 추적: 주 콘텐츠와 방송시간 대비 팔로워 성장."""
import concurrent.futures as futures
import datetime as dt
import json
import sqlite3
import statistics
import urllib.parse as url
from collections import defaultdict

from chzzk_details import milestone_value
from radar import CH, DATA, KST, NOW, card, fetch, objects

SOURCE = "팔로워 돌파"
TRACK_DAYS = 30
MAX_TRACK = 40
# 첫 번째가 아닌 탭(chip)의 방송 목록 주소는 공개 문서가 없어 후보를 차례로 시도해요.
CHIP_CANDIDATES = ("home/manual-components/{n}", "manual-components/{n}",
                   "topics/HOME/sub-topics/HOME/manual-components/{n}",
                   "topics/HOME/sub-topics/HOME/slots/{s}?manualComponentNo={n}")


def _channels_in(contents):
    out = []
    for c in contents or []:
        ch = c.get("channel") or c.get("ownerChannel") or {}
        if ch.get("channelId"):
            out.append(dict(id=ch["channelId"], name=ch.get("channelName") or ch["channelId"],
                            first_broadcast=ch.get("firstBroadcastDate") or "",
                            category=c.get("liveCategoryValue") or c.get("videoCategoryValue") or c.get("categoryValue") or ""))
    return out


def _chip_contents(slot, chip):
    for template in CHIP_CANDIDATES:
        path = template.format(n=chip.get("manualComponentNo"), s=slot.get("slotNo"))
        try:
            base, _, query = path.partition("?")
            data = fetch(CH + base, **dict(url.parse_qsl(query)))
        except Exception:
            continue
        found = [v for v in objects(data) if isinstance(v.get("channel") or v.get("ownerChannel"), dict)]
        if found:
            return found
    return None


def corner():
    """오늘 홈 편성에서 100~500명 돌파 코너를 찾아요."""
    slots = fetch(CH + "topics/HOME/sub-topics/HOME/main", slotSize=8)["content"]["slots"]
    found, titles, failed = {}, [], []
    for slot in slots:
        chips = (slot.get("slotExtra") or {}).get("chips") or []
        heads = [(slot.get("slotTitle"), None)] + [(c.get("title"), (i, c)) for i, c in enumerate(chips)]
        for title, chip in heads:
            value = milestone_value(title)
            if not value:
                continue
            titles.append(f"{title} (팔로워 {value}명 돌파)")
            if chip is None or chip[0] == 0:
                contents = slot.get("slotContents") or []
            else:
                contents = _chip_contents(slot, chip[1])
            if contents is None:
                failed.append(title)
                continue
            for ch in _channels_in(contents):
                found.setdefault(ch["id"], dict(ch, milestone=value, corner=title))
    return found, titles, failed


def _previous():
    try:
        with sqlite3.connect(DATA / "history.db", timeout=30) as db:
            floor = (NOW - dt.timedelta(days=TRACK_DAYS)).date().isoformat()
            rows = db.execute("SELECT day,payload FROM samples WHERE source=? AND day>=? ORDER BY day", (SOURCE, floor)).fetchall()
    except sqlite3.Error:
        return {}
    tracked = {}
    for day, payload in rows:
        for cid, c in (json.loads(payload).get("channels") or {}).items():
            tracked[cid] = dict(id=cid, name=c["name"], milestone=c.get("milestone"), corner=c.get("corner", ""),
                                first_seen=c.get("first_seen") or day, first_broadcast=c.get("first_broadcast", ""),
                                category=c.get("category", ""))
    return tracked


def _snapshot(ch):
    info = fetch(CH + "channels/" + ch["id"])["content"]
    vids = fetch(CH + "channels/" + ch["id"] + "/videos", sortType="LATEST", pagingType="PAGE", page=0, size=30)["content"]
    videos = [dict(cat=v.get("videoCategoryValue") or "기타", cat_id=v.get("videoCategory") or "", cat_type=v.get("categoryType") or "",
                   dur=int(v.get("duration") or 0), date=v.get("publishDate") or "", type=v.get("videoType") or "")
              for v in vids.get("data") or [] if v.get("videoType") in (None, "REPLAY")]
    return dict(ch, name=info.get("channelName") or ch["name"], followers=int(info.get("followerCount") or 0),
                live=bool(info.get("openLive")), video_total=int(vids.get("totalCount") or len(videos)), videos=videos)


def milestones():
    today, titles, failed = corner()
    tracked = _previous()
    for cid, ch in today.items():
        tracked[cid] = dict(tracked.get(cid, {}), **ch, first_seen=tracked.get(cid, {}).get("first_seen") or NOW.date().isoformat())
    # 오늘 코너 채널을 먼저, 나머지는 최근에 코너에 나온 채널부터 최대 40곳을 갱신해요.
    order = sorted(tracked.values(), key=lambda c: c.get("first_seen", ""), reverse=True)
    order = sorted(order, key=lambda c: c["id"] not in today)[:MAX_TRACK]
    channels = {}
    with futures.ThreadPoolExecutor(max_workers=4) as pool:
        for ch, snap in zip(order, pool.map(lambda c: _safe(_snapshot, c), order)):
            channels[ch["id"]] = snap or dict(ch, error="채널 정보를 불러오지 못했어요")
    return dict(today=sorted(today), titles=titles, failed=failed, channels=channels)


def _safe(fn, arg):
    try:
        return fn(arg)
    except Exception:
        return None


# ---------------------------------------------------------------- 분석
def _hours(videos):
    return sum(v["dur"] for v in videos) / 3600


def _top_categories(videos, n=3):
    hours = defaultdict(float)
    for v in videos:
        hours[v["cat"]] += v["dur"] / 3600
    total = sum(hours.values()) or 1
    return [(c, h, 100 * h / total) for c, h in sorted(hours.items(), key=lambda x: -x[1])[:n]]


def _parse(text):
    try:
        return dt.datetime.fromisoformat(text).replace(tzinfo=KST)
    except (TypeError, ValueError):
        return None


def growth_rows(data, history):
    rows = []
    for cid, c in (data.get("channels") or {}).items():
        if c.get("error") or "followers" not in c:
            continue
        measured = None
        for stamp, past in reversed(history):          # 가장 오래된 기록부터
            old = (past.get("channels") or {}).get(cid)
            if old and old.get("followers") is not None:
                since = dt.datetime.fromisoformat(stamp)
                hours = sum(v["dur"] for v in c["videos"] if (_parse(v["date"]) or since) > since) / 3600
                days = max(1, (NOW - since).days)
                measured = (c["followers"] - old["followers"], hours, days)
                break
        if measured and measured[1] >= 1:
            gain, hours, days = measured
            rate = gain / hours
            detail = f"실측 {days}일 · 팔로워 {gain:+,}명 / 방송 {hours:.1f}시간 → 방송 1시간당 {rate:+.1f}명"
            rows.append((0, -rate, card(c["name"], detail + f" · 현재 {c['followers']:,}명", "https://chzzk.naver.com/" + cid)))
            continue
        vids = c["videos"]
        if not vids:
            continue
        est_hours = statistics.median(v["dur"] for v in vids) / 3600 * max(c.get("video_total", 0), len(vids))
        rate = c["followers"] / max(1, est_hours)
        start = _parse(c.get("first_broadcast"))
        age = f" · 첫 방송 후 {(NOW - start).days:,}일" if start else ""
        detail = (f"추정 · 팔로워 {c['followers']:,}명 / 누적 방송 약 {est_hours:,.0f}시간(다시보기 {c.get('video_total',0):,}개 기준)"
                  f" → 방송 1시간당 {rate:.1f}명{age}")
        rows.append((1, -rate, card(c["name"], detail, "https://chzzk.naver.com/" + cid)))
    rows.sort(key=lambda x: (x[0], x[1]))
    return [r for *_, r in rows]


def corner_rows(data):
    rows = []
    channels = data.get("channels") or {}
    for cid in data.get("today") or []:
        c = channels.get(cid) or {}
        parts = [f"선정필요 : 100~500명 · 팔로워 {c.get('milestone')}명 돌파 확인"]
        if "followers" in c:
            parts.append(f"현재 팔로워 {c['followers']:,}명")
        if c.get("videos"):
            tops = _top_categories(c["videos"])
            parts.append("주 콘텐츠 " + ", ".join(f"{name} {share:.0f}%" for name, _, share in tops))
            parts.append(f"최근 다시보기 {len(c['videos'])}개 {_hours(c['videos']):.0f}시간")
        if c.get("category"):
            parts.append(f"선정 당시 {c['category']}")
        rows.append(card(c.get("name", cid), " · ".join(parts), "https://chzzk.naver.com/" + cid))
    for title in data.get("failed") or []:
        rows.append(card(title, "선정필요 : 100~500명 · 돌파 코너는 확인했지만 이 탭의 채널 목록을 불러오지 못했어요. 홈에서 직접 확인하세요.",
                         "https://chzzk.naver.com/"))
    return rows


def content_rows(data):
    hours, chans, links = defaultdict(float), defaultdict(set), {}
    for cid, c in (data.get("channels") or {}).items():
        for v in c.get("videos") or []:
            hours[v["cat"]] += v["dur"] / 3600
            chans[v["cat"]].add(cid)
            if v.get("cat_id") and v.get("cat_type"):
                links[v["cat"]] = f"https://chzzk.naver.com/category/{v['cat_type']}/{url.quote(v['cat_id'])}"
    total = sum(hours.values()) or 1
    ranked = sorted(hours, key=lambda k: (-len(chans[k]), -hours[k]))
    return [card(k, f"돌파 채널 {len(chans[k])}곳 · 방송 {hours[k]:,.0f}시간 (전체의 {100*hours[k]/total:.0f}%)", links.get(k, ""))
            for k in ranked]


def panels(state, history):
    info = state.get(SOURCE) or {}
    data = info.get("data") or {}
    out = []
    today_note = ("오늘 홈에서 확인한 코너: " + " / ".join(data["titles"])) if data.get("titles") else "오늘 홈 편성에는 100~500명 돌파 코너가 없어요. 코너가 나타나면 자동으로 채널을 기록해요."
    out.append(dict(tab="치지직", title="팔로워 돌파 코너 선정 채널", source=SOURCE, rows=corner_rows(data)[:15],
                    note="홈 편성 제목에서 팔로워 100~500명 돌파가 확인된 코너만 표시해요. 주 콘텐츠는 최근 다시보기 30개의 방송 시간 비중이에요. " + today_note))
    out.append(dict(tab="치지직", title="돌파 채널들이 많이 한 콘텐츠", source=SOURCE, rows=content_rows(data)[:15],
                    note=f"최근 {TRACK_DAYS}일 동안 돌파 코너에 나온 채널들의 다시보기를 카테고리별로 합산했어요. 여러 채널이 함께 한 카테고리를 먼저 보여줘요."))
    out.append(dict(tab="치지직", title="방송시간 대비 팔로워 성장이 빠른 채널", source=SOURCE, rows=growth_rows(data, history.get(SOURCE, []))[:15],
                    note="실측: 이전 수집 이후 늘어난 팔로워 ÷ 그 사이 방송 시간(다시보기 기준). 추정: 현재 팔로워 ÷ 다시보기 개수×평균 방송 길이. 다시보기를 지우거나 비공개로 한 채널은 실제보다 빠르게 보일 수 있어요."))
    return out
