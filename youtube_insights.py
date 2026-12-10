"""한국 유튜브 분석: 요즘 조회수가 잘 나오는 콘텐츠 유형, 제목 해부, 어그로 장치."""
import datetime as dt
import re
import statistics
from collections import defaultdict

from radar import card

# 콘텐츠 유형: (이름, 제목·태그 패턴, YouTube 카테고리 ID)
CONTENT_TYPES = [
    ("먹방·음식", r"먹방|mukbang|맛집|요리|레시피|라면|치킨|분식|편의점|디저트|ASMR.*먹|먹는", {"26"}),
    ("아이돌·K팝", r"아이돌|직캠|컴백|무대|뮤비|안무|케이팝|kpop|k-pop|엔믹스|아일릿|뉴진스|아이브|르세라핌|에스파|세븐틴|BTS|방탄|블랙핑크|트와이스", set()),
    ("예능·방송 클립", r"예능|런닝맨|놀면 뭐하니|나혼자|무한도전|1박2일|아는 형님|핑계고|유퀴즈|지구오락실|TOP\s?\d|모음|레전드\s?장면|명장면", {"24"}),
    ("게임", r"게임|롤|LOL|리그 ?오브|배그|발로란트|마크|마인크래프트|메이플|로스트아크|피파|FC ?온라인|오버워치|스타|공포게임|GTA", {"20"}),
    ("챌린지·댄스", r"챌린지|challenge|댄스|춤|dance", set()),
    ("실험·도전", r"도전|해봤|해 ?봄|실험|버티기|살아남기|\d+일\s|\d+시간 동안|\d+만 ?원으로|vs|VS|대결", set()),
    ("썰·스토리", r"썰|사연|실화|사건|참교육|역대급 손님|진상|레전드 썰|라디오", set()),
    ("리액션", r"리액션|반응|reaction|보는\s?(?:외국인|한국인)|외국인\s?반응", set()),
    ("가족·커플·일상", r"가족|엄마|아빠|아들|딸|남편|아내|부부|커플|남친|여친|브이로그|vlog|일상|육아|아기", set()),
    ("코미디·스케치", r"ㅋㅋ|웃긴|개그|코미디|스케치|상황극|공감|병맛|밈", {"23"}),
    ("동물", r"강아지|고양이|댕댕|냥|동물|햄스터|펭귄|판다|푸바오", {"15"}),
    ("스포츠", r"축구|야구|농구|배구|골프|격투|UFC|손흥민|이강인|김연경|KBO|프리미어", {"17"}),
    ("정보·리뷰", r"리뷰|후기|추천|비교|꿀팁|팁|방법|하는 법|정리|언박싱|가성비|사용기", {"26", "28"}),
    ("뉴스·이슈", r"뉴스|속보|논란|이슈|사과|해명|정치|경제|발표", {"25"}),
    ("영화·드라마", r"영화|드라마|결말|몰아보기|요약|리뷰.*(?:영화|드라마)|넷플릭스|티빙|디즈니", {"1", "44"}),
]

# 제목 장치: (이름, 패턴, 왜 클릭을 부르나)
HOOKS = [
    ("결말 숨기기", r"결국|알고 ?보니|정체|이유|비밀|진실|반전|끝까지|마지막에|결말|했더니|해봤더니|하자|순간|그 ?후|생기는 일|일어난 일|벌어진 일|되는 법|하는 법",
     "결과를 제목에 쓰지 않고 '무슨 일이 있었는지'만 던져서, 답을 알려면 눌러야 하는 정보 공백을 만들어요."),
    ("강한 감정 단어", r"미쳤|미친|충격|레전드|역대급|소름|경악|실화|대박|난리|ㄷㄷ|미침|오열|폭발|찢었",
     "'평범한 영상이 아니다'라는 신호를 줘서 스크롤하던 손을 멈추게 해요. 단, 내용이 못 따라가면 이탈률이 높아져요."),
    ("웃음 신호", r"ㅋㅋ|ㅎㅎ|🤣|😂|😆",
     "'이미 웃긴 영상'이라는 반응을 미리 보여줘서 부담 없이 누르게 해요. 친구가 보내준 링크 같은 느낌을 줘요."),
    ("숫자·순위", r"TOP\s?\d|\d+\s?위|\d+\s?가지|\d+\s?개|\d+\s?일|\d+\s?시간|\d+\s?만\s?원|\d+\s?억|\d+\s?명|\d+\s?kg|\d+\s?년",
     "구체적인 숫자는 분량·규모를 약속해서 '얼마나 대단한지'를 바로 가늠하게 해요. 막연한 말보다 믿음이 가요."),
    ("도전·대결 구도", r"도전|챌린지|해봤|해 ?봄|vs|VS|대결|버티기|살아남기|이기면|지면|성공|실패",
     "결과가 정해지지 않은 상황이라 '그래서 됐을까?'가 궁금해져요. 승패·성공 여부가 끝까지 보게 만드는 장치예요."),
    ("비교·차이", r"차이|비교|\d+\s?년차|전후|vs|VS|대\s?(?:한국|외국)",
     "두 대상을 나란히 놓으면 '뭐가 다를까'를 확인하고 싶어져요. 둘 중 한쪽에 속한 사람은 자기 얘기라 더 눌러요."),
    ("콕 집은 대상", r"한국인|외국인|직장인|엄마|아빠|남친|여친|학생|자취|MZ|부부|남편|아내|사장님|알바|선생님|아들|딸",
     "보는 사람이 '내 얘기' 혹은 '내 주변 얘기'로 느끼게 해서 공감·참견하고 싶은 마음을 건드려요."),
    ("질문 던지기", r"\?|？|할까|일까|인가|나요|까요|될까|했을까",
     "질문을 받으면 답을 확인하고 싶어지는 심리를 이용해요. 댓글로 의견을 남기게 하는 효과도 있어요."),
    ("손해·경고", r"절대|하지\s?마|주의|조심|모르면|후회|필수|꼭 보|안 보면|망함|금지",
     "손해를 피하고 싶은 마음이 이득보다 크게 작동해요. '모르면 나만 손해'라는 느낌이 클릭을 불러요."),
    ("대사·말줄임", r"[\"“”‘’'「」]|\.\.\.|…",
     "등장인물의 한마디나 끝나지 않은 말(…)을 그대로 따와서 장면을 머릿속에 그리게 해요. 그 말이 나온 맥락이 궁금해져요."),
    ("반응·표정 약속", r"반응|리액션|표정|오열|당황|정색|빵 터|울컥",
     "내용보다 '사람의 감정 변화'를 보여주겠다고 약속해요. 남의 반응을 보는 재미는 언어 장벽 없이 통해요."),
    ("해시태그·이름 노출", r"#\S+",
     "아는 사람·작품 이름을 해시태그로 붙여 검색·추천에 함께 노출되고, 처음 보는 사람에게도 친숙함을 줘요."),
]


def _rate(v, stamp):
    hours = (dt.datetime.fromisoformat(stamp) - dt.datetime.fromisoformat(v["published"].replace("Z", "+00:00"))).total_seconds() / 3600
    return v["views"] / max(1, hours)


def korean_sample(videos, stamp):
    """한국어·비음악 영상과 게시 후 시간당 조회."""
    out = []
    for i, v in videos.items():
        if v.get("korean") is False or v["groups"] == ["음악"] or not v["groups"]:
            continue
        out.append((_rate(v, stamp), i, v))
    return sorted(out, key=lambda x: -x[0])


def classify(v):
    text = v["title"] + " " + " ".join(v.get("tags", []))
    found = [name for name, pattern, _ in CONTENT_TYPES if re.search(pattern, text, re.I)]
    if not found:  # 제목·태그로 못 정하면 YouTube 카테고리로 보완해요(인물/블로그는 너무 넓어서 제외).
        found = [name for name, _, cats in CONTENT_TYPES if v.get("category") in cats - {"22"}]
    return found or ["기타"]


def hooks_of(title):
    return [(name, why) for name, pattern, why in HOOKS if re.search(pattern, title, re.I)]


def link(i):
    return "https://www.youtube.com/watch?v=" + i


def content_rows(sample):
    buckets = defaultdict(list)
    for rate, i, v in sample:
        for kind in classify(v)[:2]:
            buckets[kind].append((rate, i, v))
    rows = []
    for kind, items in buckets.items():
        if kind == "기타" or len(items) < 2:
            continue
        rates = [r for r, _, _ in items]
        med = statistics.median(rates)
        channels = len({v["channel"] for _, _, v in items})
        shorts = 100 * sum(v.get("seconds", 999) <= 60 for _, _, v in items) / len(items)
        top = items[0]
        examples = " / ".join(f"「{v['title'][:40]}」" for _, _, v in items[:2])
        detail = (f"영상 {len(items)}개 · 채널 {channels}곳 · 시간당 조회 중앙값 {med:,.0f}회 · 쇼츠 {shorts:.0f}% · 예: {examples}")
        rows.append((med * min(channels, 6), card(kind, detail, link(top[1]))))
    return [c for _, c in sorted(rows, key=lambda x: -x[0])]


def title_rows(sample, limit=12):
    rows = []
    for rate, i, v in sample[:limit]:
        found = hooks_of(v["title"])
        kinds = ", ".join(k for k in classify(v)[:2] if k != "기타")
        head = f'{v["channel"]} · {v["views"]:,}회 · 시간당 {rate:,.0f}회' + (f" · {kinds}" if kinds else "")
        if found:
            names = " + ".join(n for n, _ in found[:3])
            why = " ".join(w for _, w in found[:2])
            detail = f"{head} · 쓰인 장치: {names} → {why}"
        else:
            detail = f"{head} · 뚜렷한 제목 장치 없음 → 채널 인지도, 썸네일, 추천 알고리즘 노출의 영향이 클 수 있어요."
        rows.append(card(v["title"], detail, link(i)))
    return rows


def hook_rows(sample):
    if len(sample) < 12:
        return []
    cut = max(3, len(sample) // 4)
    top, rest = sample[:cut], sample[cut:]
    rows = []
    for name, pattern, why in HOOKS:
        hit_top = [x for x in top if re.search(pattern, x[2]["title"], re.I)]
        hit_rest = [x for x in rest if re.search(pattern, x[2]["title"], re.I)]
        if not hit_top:
            continue
        a, b = 100 * len(hit_top) / len(top), 100 * len(hit_rest) / max(1, len(rest))
        lift = a / b if b else 3.0
        examples = " / ".join(f"「{x[2]['title'][:38]}」" for x in hit_top[:2])
        detail = f"조회 상위 25% 중 {a:.0f}% (나머지 {b:.0f}%) · 왜 먹히나: {why} · 예: {examples}"
        rows.append((lift * a, card(name, detail, link(hit_top[0][1]))))
    return [c for _, c in sorted(rows, key=lambda x: -x[0])]


def panels(videos, stamp):
    sample = korean_sample(videos, stamp)
    note_base = "YouTube 한국 인기 급상승 차트와 최근 7일 한국어 검색 표본 중 한국어 영상만, 음악 차트는 빼고 봤어요."
    return [
        dict(tab="유튜브", rank=-2, title="요즘 조회수 잘 나오는 콘텐츠", source="유튜브", rows=content_rows(sample)[:15],
             note=note_base + " 콘텐츠 유형별로 게시 후 시간당 조회 중앙값과 참여 채널 수를 함께 반영해 정렬했어요."),
        dict(tab="유튜브", rank=-1, title="조회수 상위 제목 해부", source="유튜브", rows=title_rows(sample),
             note=note_base + " 시간당 조회 상위 영상의 제목에 어떤 장치가 쓰였고 왜 클릭을 부르는지 정리했어요."),
        dict(tab="유튜브", rank=0, title="어그로가 잘 끌리는 제목 장치", source="유튜브", rows=hook_rows(sample)[:15],
             note=note_base + " 조회 상위 25% 제목에 더 자주 쓰인 장치부터 보여줘요. 제목만으로 결정되진 않으니 썸네일과 첫 3초도 함께 맞추세요."),
    ]
