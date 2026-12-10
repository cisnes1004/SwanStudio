"""Interpret dated drops campaigns and follower milestone titles from CHZZK."""
import datetime as dt
import re
import unicodedata

KST = dt.timezone(dt.timedelta(hours=9))


def period_value(item, side):
    for prefix in ("dropsCampaign", "campaign", "event", "drops", ""):
        for ending in ("DateTime", "Date", "Ymdt", "At", "Time"):
            field = (prefix + side.capitalize() if prefix else side) + ending
            value = item.get(field)
            if value is None:
                continue
            text = str(value).strip()
            try:
                if re.fullmatch(r"\d{10}|\d{13}", text):
                    instant = dt.datetime.fromtimestamp(int(text)/(1000 if len(text)==13 else 1), KST)
                else:
                    instant = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
                instant = instant.replace(tzinfo=KST) if instant.tzinfo is None else instant.astimezone(KST)
                date_only = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", text))
                label = instant.strftime("%Y.%m.%d" if date_only else "%Y.%m.%d %H:%M")
                if side == "end" and date_only:
                    instant += dt.timedelta(days=1)
                return instant, label
            except (ValueError, OverflowError, OSError):
                continue
    return None


def reward_text(item):
    parts = []
    for reward in item.get("rewardList") or []:
        minutes = reward.get("conditionForMinutes")
        if reward.get("conditionType") == "TIME_BASED" and minutes:
            text = f"{minutes/60:g}시간 시청"
        else:
            text = "조건 원문 확인"
        if reward.get("codeRemainingCount") is not None:
            text += f"(코드 잔여 {reward['codeRemainingCount']:,})"
        parts.append(text)
    return " · 보상 " + ", ".join(dict.fromkeys(parts)) if parts else ""


def milestone_value(title):
    """제목에서 '팔로워 N명 돌파'의 N이 100~500(양 끝 포함)으로 확인될 때만 N을 돌려줘요."""
    text = unicodedata.normalize("NFKC", title or "")
    match = re.search(r"팔로[워우]\s*(?:수\s*)?([\d,]+)\s*명\s*돌파", text)
    if not match or re.search(r"돌파\s*(?:목표|도전|예정|직전|까지)", text):
        return None
    count = int(match[1].replace(",", "") or 0)
    return count if 100 <= count <= 500 else None


def describe_campaigns(items, ids, observed):
    results = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("dropsCampaignNo") or item.get("campaignNo") or "")
        if key and ids and key not in ids:
            continue
        name = item.get("dropsCampaignName") or item.get("campaignName") or item.get("campaignTitle") or item.get("title") or item.get("name") or "드롭스"
        start, end = period_value(item, "start"), period_value(item, "end")
        if key:
            seen.add(key)
        if not start or not end or end[0] <= start[0]:
            results.append(f"{name} · 진행 기간 미확인")
        elif start[0] <= observed < end[0]:
            results.append(f"{name} · 진행 중 · {start[1]} ~ {end[1]} (한국 시간){reward_text(item)}")
        elif observed < start[0]:
            results.append(f"{name} · 시작 예정 · {start[1]} ~ {end[1]} (한국 시간){reward_text(item)}")
    if not items or (ids - seen and not any(isinstance(x,dict) and not (x.get("dropsCampaignNo") or x.get("campaignNo")) for x in items)):
        results.append("등록 캠페인 · 진행 기간 미확인")
    return list(dict.fromkeys(results))


def home_row(title, games, link):
    text = unicodedata.normalize("NFKC", title)
    if re.search("팔로[워우]", text) and "돌파" in text:
        match = re.search(r"팔로[워우]\s*(?:수\s*)?([\d,]+)\s*명\s*돌파",text)
        if not match or not 100 <= int(match[1].replace(",","") or 0) <= 500:
            return None
        if re.search(r"돌파\s*(?:목표|도전|예정|직전|까지)",text):
            return None
        count=int(match[1].replace(",",""))
        return [title, f"선정필요 : 100~500명 · 홈 편성 제목에서 팔로워 {count}명 돌파 확인" + (" · "+games if games else ""),link]
    return [title,games,link] if games else None

