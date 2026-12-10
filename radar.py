import argparse
import concurrent.futures as futures
import datetime as dt
import getpass
import html
import json
import os
import re
import sqlite3
import statistics
import sys
import urllib.error
import urllib.parse as url
import urllib.request as http
import webbrowser
from pathlib import Path
from chzzk_details import describe_campaigns, home_row

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "SwanTrendRadar"
DATA.mkdir(parents=True, exist_ok=True)
KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST)
DAY = NOW.date().isoformat()
CH = "https://api.chzzk.naver.com/service/v1/"
STORE = "https://store.steampowered.com/"
YT = "https://www.googleapis.com/youtube/v3/"
BOARD = "https://game.naver.com/lounge/chzzk/board/"
KEYFILE = DATA / "youtube.key"
REPORT = DATA / "오늘의리포트.html"


def fetch(base, **params):
    link = base + ("?" + url.urlencode(params) if params else "")
    req = http.Request(link, headers={"User-Agent": "Mozilla/5.0 SwanRadar/1.0", "Accept": "application/json"})
    with http.urlopen(req, timeout=12) as reply:
        return json.load(reply)


def categories():
    rows = {}
    cursor = {}
    for _ in range(5):
        page = fetch(CH + "categories/live", size=20, **cursor)["content"]
        for v in page["data"]:
            t, i = v["categoryType"], v["categoryId"]
            rows[t + "/" + i] = dict(name=v["categoryValue"], viewers=int(v["concurrentUserCount"]),
                count=int(v["openLiveCount"]), drops=bool(v.get("dropsCampaignNos")), game=t == "GAME",
                campaign_ids=[str(number) for number in v.get("dropsCampaignNos") or []],
                link="https://chzzk.naver.com/category/" + t + "/" + url.quote(i))
        nxt = page.get("page", {}).get("next")
        if not nxt or nxt == cursor:
            break
        cursor = nxt
    if not rows:
        raise ValueError("카테고리 목록이 비어 있습니다.")
    def get_details(key):
        try:
            payload = fetch(CH+"categories/"+url.quote(key, safe="/")+"/info")["content"]
            items = [x for x in payload.get("dropsCampaignList") or [] if isinstance(x,dict)]
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            items = []
        numbers = [str(x.get("campaignNo")) for x in items if x.get("campaignNo")] or rows[key]["campaign_ids"]
        detailed = []
        for number in dict.fromkeys(numbers):
            # 캠페인 상세에 시작·종료일(startDate/endDate, 한국 시간)과 보상 조건이 있어요.
            try:
                detailed.append(fetch(CH+"drops/campaigns/"+url.quote(number))["content"])
            except (OSError, ValueError, TypeError, KeyError):
                detailed.extend(x for x in items if str(x.get("campaignNo")) == number)
        return detailed
    keys = [key for key, row in rows.items() if row["game"] and row["drops"]]
    with futures.ThreadPoolExecutor(max_workers=4) as pool:
        for key, items in zip(keys, pool.map(get_details,keys)):
            rows[key]["campaigns"] = items
    return rows


def placement():
    slots = fetch(CH + "topics/HOME/sub-topics/HOME/main", slotSize=8)["content"]["slots"]
    out = []
    for slot in slots:
        games = sorted({v["liveCategoryValue"] for v in slot.get("slotContents", [])
                        if v.get("categoryType") == "GAME" and v.get("liveCategoryValue")})
        chips = [c.get("title") or "" for c in (slot.get("slotExtra") or {}).get("chips") or []]
        # 편성 제목은 slotTitle이 비어 있고 chips(탭)에 들어 있어요. slotContents는 첫 번째 탭의 방송이에요.
        title = slot.get("slotTitle") or (chips[0] if chips else "") or slot.get("title") or "홈 편성"
        if games or ("돌파" in title and "팔로" in title):
            out.append([title, ", ".join(games), "https://chzzk.naver.com/"])
        for chip in chips[1:]:
            if "돌파" in chip and re.search("팔로[워우]", chip):
                out.append([chip, "", "https://chzzk.naver.com/"])
    return out


def objects(v):
    if isinstance(v, dict):
        yield v
        for child in v.values():
            yield from objects(child)
    if isinstance(v, list):
        for child in v:
            yield from objects(child)


def notices():
    out = {}
    for board in [1, 4]:
        data = fetch("https://comm-api.game.naver.com/nng_main/v1/community/lounge/chzzk/feed",
                     offset=0, limit=30, order="NEW", boardId=board, buffFilteringYN="N")["content"]
        feeds = [v for v in objects(data) if v.get("feedId") and (v.get("title") or v.get("feedTitle"))]
        if not feeds and data:
            raise ValueError("라운지 게시글 형식을 확인해야 합니다.")
        for v in feeds:
            title = html.unescape(v.get("title") or v["feedTitle"])
            body = title + " " + re.sub("<[^>]+>", " ", str(v.get("contents", "")))
            labels = []
            if board == 1 and re.search("드롭스|drops", title, re.I):
                labels.append("드롭스 공지")
            if board == 1 and re.search("모집|대회|이벤트|치지직컵|참가|페스티벌|챌린지", title):
                labels.append("공식 게시판 행사 · 주최/마감 원문 확인")
            amount = r"(\d+(?:[,.]\d+)*)\s*(천|만|k)?"
            patterns = [r"팔로[워우](?:\s*수)?[\s:：]*" + amount + r"\s*명?\s*(?:이상|부터|↑)",
                        amount + r"\s*명?\s*(?:이상(?:의)?\s*팔로워|팔로워\s*이상)"]
            for m in (m for pattern in patterns for m in re.finditer(pattern, body, re.I)):
                n = float(m[1].replace(",", "")) * {"천":1000, "만":10000, "k":1000}.get((m[2] or "").lower(), 1)
                if n >= 1000:
                    labels.append(f"팔로워 {n:,.0f}명 이상 문구 · 참가 조건 확인")
                    break
            if labels:
                out[str(v["feedId"])] = [title, " · ".join(labels), BOARD + "detail/" + str(v["feedId"])]
    return list(out.values())


def steam():
    data = fetch(STORE + "api/featuredcategories", cc="kr", l="koreana")
    games = {}
    for group in ("specials", "top_sellers", "new_releases", "coming_soon"):
        for v in (data.get(group) or {}).get("items", []):
            if v.get("type", 0) != 0:
                continue
            game = games.setdefault(str(v["id"]), dict(name=v["name"], discount=v.get("discount_percent", 0),
                                        price=v.get("final_price"), currency=v.get("currency"), groups=[]))
            game["groups"].append(group)
    return games


def youtube_key():
    key = (os.getenv("YOUTUBE_API_KEY") or (KEYFILE.read_text().strip() if KEYFILE.exists() else ""))
    if not key:
        raise ValueError("YouTube설정.cmd에서 API 키를 입력하세요.")
    return key


HANGUL = re.compile("[가-힣]")


def is_korean(title, channel="", tags=(), lang=""):
    return bool(HANGUL.search(title) or HANGUL.search(channel)) or (lang or "").lower().startswith("ko")


def youtube():
    key = youtube_key()
    after = (NOW - dt.timedelta(days=7)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    groups, charted = {}, set()
    # YouTube 공식 한국 차트(한국 사용자 기준 인기 급상승): 전체·음악·게임. 호출당 1단위로 저렴해요.
    for group, params in [("인기", {}), ("음악", {"videoCategoryId":"10"}), ("게임", {"videoCategoryId":"20"})]:
        try:
            chart = fetch(YT+"videos", part="id", chart="mostPopular", regionCode="KR",
                          maxResults=50, key=key, **params)["items"]
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
            chart = []
        for item in chart:
            groups.setdefault(item["id"], []).append(group)
            charted.add(item["id"])
    # 검색 표본: 최근 7일 한국 지역·한국어 우선. 한국어 영상만 남겨요(차트 영상은 그대로 둬요).
    searches = [("게임", {"videoCategoryId":"20"}),
                ("밈·쇼츠", {"q":"밈|챌린지|ㅋㅋㅋ|레전드|웃긴", "videoDuration":"short"}),
                ("콘텐츠", {"q":"예능|먹방|브이로그|도전|합방|리뷰|썰|리액션"})]
    for group, params in searches:
        items = fetch(YT+"search", part="id", type="video", regionCode="KR", relevanceLanguage="ko",
                      order="viewCount", publishedAfter=after, maxResults=50, key=key, **params)["items"]
        for item in items:
            groups.setdefault(item["id"]["videoId"], []).append(group)
    vids = {}
    ids = list(groups)
    for start in range(0, len(ids), 50):
        items = fetch(YT+"videos", part="snippet,statistics,contentDetails", id=",".join(ids[start:start+50]), key=key)["items"]
        for v in items:
            s = v["snippet"]
            title = html.unescape(s["title"])
            lang = s.get("defaultAudioLanguage") or s.get("defaultLanguage") or ""
            korean = is_korean(title, s["channelTitle"], s.get("tags", []), lang)
            if v["id"] not in charted and not korean:
                continue
            duration = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", v["contentDetails"]["duration"])
            seconds = sum(int(n or 0)*k for n,k in zip(duration.groups(), (3600,60,1))) if duration else 99999
            kinds = [g for g in dict.fromkeys(groups[v["id"]]) if g != "밈·쇼츠" or seconds <= 180 or "밈" in title]
            vids[v["id"]] = dict(title=title, tags=s.get("tags", [])[:25], channel=s["channelTitle"],
                published=s["publishedAt"], views=int(v["statistics"].get("viewCount", 0)), groups=kinds,
                seconds=seconds, category=s.get("categoryId", ""), korean=korean, chart=v["id"] in charted)
    return vids


def short(x):
    return re.sub(r"[\W_]+", "", x.casefold())


def card(title, detail, link="", alt="", altlink=""):
    return dict(title=title, detail=detail, link=link, alt=alt, altlink=altlink)


def elapsed(stamp, past):
    return max(1, (dt.datetime.fromisoformat(stamp)-dt.datetime.fromisoformat(past.replace("Z","+00:00"))).total_seconds()/3600)


def analyze(state, history):
    panels = []
    def section(tab, title, note, rows, source):
        panels.append(dict(tab=tab,title=title,note=note,rows=rows[:15],source=source))
    cats = state["치지직"]["data"] or {}
    previous = history.get("치지직", [])
    rows, spikes, drops = [], [], []
    for k,c in sorted(cats.items(), key=lambda item:-item[1]["viewers"]):
        prior = [snap[k] for stamp,snap in previous if k in snap and abs((dt.datetime.fromisoformat(stamp).hour - dt.datetime.fromisoformat(state["치지직"]["time"]).hour + 12)%24-12)<=2]
        avg = c["viewers"]/max(1,c["count"])
        diff = c["viewers"] - statistics.median(x["viewers"] for x in prior) if prior else None
        detail = f'동시 시청 {c["viewers"]:,}명 · 방송 {c["count"]}개 · 방송당 평균 {avg:,.0f}명'
        if diff is not None:
            detail += f" · 평소 대비 {diff:+,.0f}명"
        rows.append(card(c["name"], detail, c["link"]))
        if prior:
            base = statistics.median(x["count"] for x in prior)
            delta = c["count"]-base
            if delta >= 3 and c["count"] >= base*1.5:
                spikes.append((delta,card(c["name"],f'방송 {base:g} → {c["count"]}개 · {len(prior)}일 비교', c["link"])))
        if c["drops"] and c["game"]:
            details = describe_campaigns(c.get("campaigns",[]), set(c.get("campaign_ids",[])),
                                         dt.datetime.fromisoformat(state["치지직"]["time"]))
            if details:
                drops.append(card(c["name"], " / ".join(details), c["link"]))
    section("치지직","시청자가 모인 카테고리","관측 상위 최대 100개 중 동시 시청자 순. 방송당 평균에는 대형 채널의 영향이 포함돼요.",rows,"치지직")
    section("치지직","방송 수 급증","직전 7일 중 같은 시간대(±2시간) 중앙값보다 50% 이상, 3개 이상 증가한 카테고리예요. 첫날은 기준을 모아요.",[x for _,x in sorted(spikes,key=lambda x:-x[0])],"치지직")
    section("치지직","드롭스 진행 게임","수집 시점 기준 · 진행기간 확인 후 명시. 기간을 확인하지 못한 캠페인은 미확인으로 표시해요.",drops,"치지직")
    section("치지직","드롭스 공지와 참가 기회","공식 공지·자유게시판 최신 각 30건에서 행사와 팔로워 조건을 찾아요. 원문에서 접수 기간을 확인하세요.",[card(*x) for x in state["라운지"]["data"] or []],"라운지")
    home = [home_row(*x) for x in state["홈 편성"]["data"] or []]
    section("치지직","치지직 홈 편성","팔로워 돌파 코너는 홈 편성 제목에 명시된 100~500명만 표시해요. 다른 게임 편성은 함께 볼 수 있어요.",[card(*x) for x in home if x],"홈 편성")
    videos = state["유튜브"]["data"] or {}
    stamp = state["유튜브"]["time"]
    ranked = []
    for i,v in videos.items():
        if v.get("korean") is False and "음악" not in v["groups"]:
            continue  # 한국 차트에 올랐어도 한국어가 아닌 영상은 분석에서 빼요(음악 차트는 예외).
        old = next(((s,items[i]) for s,items in history.get("유튜브",[]) if i in items),None)
        rate = (max(0,v["views"]-old[1]["views"])/elapsed(stamp,old[0]) if old else v["views"]/elapsed(stamp,v["published"]))
        detail = f'{v["channel"]} · {v["views"]:,}회 · '+("관측 간 " if old else "게시 후 평균 ")+f"시간당 {rate:,.0f}회"
        ranked.append((rate,v,card(v["title"],detail,"https://www.youtube.com/watch?v="+i)))
    ranked.sort(key=lambda x:-x[0])
    sample_note = "최근 7일 한국 지역·한국어 검색 표본과 YouTube 한국 인기 급상승 차트 중 한국어 영상만 시간당 조회 순으로 정렬했어요."
    music_note = "YouTube 한국 인기 음악 차트(한국 사용자 기준 인기 급상승) 영상을 시간당 조회 순으로 정렬했어요. 쇼츠 배경음 사용 횟수는 YouTube가 공개하지 않아 포함하지 않아요."
    for group,title in [("밈·쇼츠","밈과 쇼츠 후보"),("음악","한국인이 많이 듣는 음악"),("콘텐츠","반응이 빠른 콘텐츠")]:
        wanted = {"콘텐츠","인기"} if group=="콘텐츠" else {group}
        section("유튜브",title,music_note if group=="음악" else sample_note,
                [c for _,v,c in ranked if wanted & set(v["groups"]) and v["groups"]!=["음악"]],"유튜브")
    catalog = state["스팀"]["data"] or {}
    games = {}
    for i,v in catalog.items():
        games[short(v["name"])]=(v["name"],i)
    aliases = {"스타듀밸리":413150,"배틀그라운드":578080,"스텔라블레이드":348970,"엘든링":1245620,"리썰컴퍼니":1966720,"데드바이데이라이트":381210,"발더스게이트3":1086940,"몬스터헌터와일즈":2246340,"테라리아":105600,"림월드":294100,"오버워치2":2357570,"카운터스트라이크2":730,"발헤임":892970,"팰월드":1623730}
    for name,i in aliases.items():
        games[short(name)]=(catalog.get(str(i),{}).get("name",name),str(i))
    for c in cats.values():
        if c["game"]:
            games.setdefault(short(c["name"]),(c["name"],None))
    hits = {}
    for rate,v,clip in ranked:
        if "게임" not in v["groups"]:
            continue
        terms = [short(v["title"])] + [short(t) for t in v["tags"]]
        for term,(name,i) in games.items():
            if len(term)<2 or not any(term == t or (len(term)>=3 and term in t) for t in terms):
                continue
            bucket = hits.setdefault(i or name,dict(name=name,id=i,rate=0,clips=[]))
            if clip["link"] not in [x["link"] for x in bucket["clips"]]:
                bucket["rate"]+=rate
                bucket["clips"].append(clip)
    hot, deals = [], []
    for b in sorted(hits.values(),key=lambda x:-x["rate"]):
        i=b["id"]
        link=STORE+"app/"+i+"/" if i else STORE+"search/?"+url.urlencode({"term":b["name"]})
        detail=f'표본 영상 {len(b["clips"])}개 · 합산 시간당 {b["rate"]:,.0f}회'
        row=card(b["name"],detail,link,"대표 영상",b["clips"][0]["link"])
        if not i:
            row["detail"]+=" · Steam 검색 결과에서 입점 확인"
        hot.append(row)
        offer=catalog.get(i,{})
        if offer.get("discount",0)>0:
            deals.append(dict(row,detail=f'{offer["discount"]}% 할인 · '+detail))
    section("게임·할인","유튜브에서 뜨는 게임","영상 제목·태그를 치지직 게임명, Steam 추천 목록, 한글 별칭과 대조해요. 게임명을 확인한 표본만 합산해요.",hot,"유튜브")
    section("게임·할인","조회 반응이 있는 Steam 할인 게임","한국 Steam 추천 목록에서 할인이 확인된 게임과 유튜브 게임 표본이 겹친 결과예요.",deals,"유튜브 + 스팀")
    return panels

