try:
    import msvcrt  # Windows 전용(중복 실행 잠금). 클라우드(리눅스)에서는 없어요.
except ImportError:
    msvcrt = None
import browser_publish
import subprocess
from radar import *
from report_archive import save_reports
import trends
import chzzk_growth


CLOUD_MARKER = "cloud-mode.txt"


def collect():
    collectors = {"치지직":categories, "라운지":notices, "홈 편성":placement, "유튜브":youtube, "스팀":steam,
                  "팔로워 돌파":chzzk_growth.milestones}
    state, history = {}, {}
    with sqlite3.connect(DATA/"history.db", timeout=30) as db:
        db.execute("CREATE TABLE IF NOT EXISTS samples (source TEXT, day TEXT, stamp TEXT, payload TEXT, PRIMARY KEY(source,day))")
        prepare_slots(db)

        def record(source, get_result):
            error = ""
            try:
                result = get_result()
                if source == "치지직":
                    save_slot(db, result)
                db.execute("INSERT OR REPLACE INTO samples VALUES (?,?,?,?)",
                           (source,DAY,NOW.isoformat(),json.dumps(result,ensure_ascii=False)))
            except urllib.error.HTTPError as exc:
                reason = ""
                try:
                    body = json.loads(exc.read().decode("utf-8", "replace"))["error"]
                    reason = " · " + ", ".join(e.get("reason","") for e in body.get("errors",[]) if e.get("reason"))
                except Exception:
                    pass
                error = f"HTTP {exc.code}{reason} · 키 설정, 호출 한도 또는 원본 서비스 상태를 확인하세요."
            except ValueError as exc:
                error = str(exc)[:140]
            except Exception as exc:
                error = f"수집 실패 ({type(exc).__name__}) · 인터넷 연결 또는 원본 형식을 확인하세요."
            latest = db.execute("SELECT day,stamp,payload FROM samples WHERE source=? ORDER BY day DESC LIMIT 1",(source,)).fetchone()
            state[source] = dict(time=latest[1] if latest else "",data=json.loads(latest[2]) if latest else None,error=error)
            if latest:
                history[source] = [(s,json.loads(p)) for s,p in db.execute(
                    "SELECT stamp,payload FROM samples WHERE source=? AND day<? AND day>=date(?, '-7 days') ORDER BY day DESC",
                    (source,latest[0],latest[0]))]

        with futures.ThreadPoolExecutor(max_workers=6) as pool:
            jobs = {s:pool.submit(fn) for s,fn in collectors.items()}
            for source,job in jobs.items():
                record(source, job.result)
        # 블루오션 게임의 방송자 팔로워·방송 시간은 오늘 치지직 결과가 있어야 조회할 수 있어요.
        record("블루오션", lambda: trends.blue_details(state["치지직"]["data"] or {}))
        slots = load_slots(db)
    output = make_report(state, history, NOW, slots)
    save_reports(DATA, ROOT, REPORT, DAY, output)


def prepare_slots(db):
    db.execute("CREATE TABLE IF NOT EXISTS slots (day TEXT, hour INTEGER, stamp TEXT, payload TEXT, PRIMARY KEY(day,hour))")


def save_slot(db, cats):
    hour = trends.slot_hour(NOW)
    gap = abs(NOW.hour + NOW.minute/60 - hour)
    if min(gap, 24 - gap) > 1.5:
        return  # 수집 시간대(1·13·17·21시 ±1시간 30분)를 벗어난 수동 실행은 시간대 기록에 넣지 않아요.
    # 새벽 1시 수집은 전날 밤 방송 흐름이라 전날 날짜로 묶어요.
    day = (NOW - dt.timedelta(hours=3)).date().isoformat()
    db.execute("INSERT OR REPLACE INTO slots VALUES (?,?,?,?)",
               (day, hour, NOW.isoformat(), json.dumps(trends.compact_categories(cats), ensure_ascii=False)))


def load_slots(db):
    floor = (NOW - dt.timedelta(days=7)).date().isoformat()
    return [(d, h, json.loads(p)) for d, h, p in
            db.execute("SELECT day,hour,payload FROM slots WHERE day>=? ORDER BY day", (floor,))]


def collect_slot():
    """치지직만 가볍게 수집해 시간대 기록에 쌓아요(리포트는 다음 전체 수집 때 갱신)."""
    cats = categories()
    with sqlite3.connect(DATA/"history.db", timeout=30) as db:
        prepare_slots(db)
        save_slot(db, cats)


def make_report(state, history, when, slots=()):
    panels=analyze(state,history)
    panels=trends.order_panels(panels+trends.extra_panels(state,history,list(slots)))
    for p in panels:
        if p["tab"]=="게임·할인" and any(state[s]["error"] for s in ("치지직","스팀","유튜브")):
            p["note"]+=" 일부 연동이 지연되어 매칭 범위나 할인 정보의 시점에 차이가 있어요."
    return dict(stamp=when.strftime("%Y.%m.%d %H:%M KST"),panels=panels,
                status={k:{a:v[a] for a in ("time","error")} for k,v in state.items()})


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--key",action="store_true")
    parser.add_argument("--silent",action="store_true")
    parser.add_argument("--github-login",action="store_true")
    parser.add_argument("--publish-only",action="store_true")
    parser.add_argument("--chzzk-only",action="store_true")
    parser.add_argument("--private-setup",action="store_true")
    args=parser.parse_args()
    if args.private_setup:
        import my_channel
        my_channel.setup(ROOT, DATA, NOW)
        return
    if args.chzzk_only:
        try:
            collect_slot()
            print("치지직 시간대 기록을 저장했어요.")
        except Exception as exc:
            print("치지직 시간대 수집 실패:", type(exc).__name__)
            sys.exit(1)
        return
    if args.github_login or args.publish_only:
        if args.github_login or (DATA/browser_publish.MARKER).exists():
            sys.exit(0 if browser_publish.publish(DATA, ROOT, args.github_login) else 1)
        sys.exit(subprocess.call(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                  "-File", str(ROOT/"pages.ps1")]))
    if args.key:
        print("Google Cloud에서 YouTube Data API v3를 사용 설정하고 API 키를 만드세요.\nhttps://console.cloud.google.com/apis/library/youtube.googleapis.com\n키는 현재 Windows 사용자 폴더에 저장합니다.")
        key=getpass.getpass("YouTube API 키 입력 (화면에 표시되지 않음): ").strip()
        if key:
            temp=KEYFILE.with_suffix(".tmp")
            temp.write_text(key,encoding="ascii")
            temp.replace(KEYFILE)
            print("저장했어요. 대시보드를 다시 실행하세요.")
        return
    with (DATA/"update.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            print("이미 수집 중입니다. 잠시 뒤 대시보드를 열어주세요.")
            return
        print("방송 트렌드를 확인하고 있어요...",flush=True)
        collect()
        if (DATA/CLOUD_MARKER).exists():
            print("공개 사이트는 GitHub 클라우드가 갱신해요. PC에서는 올리지 않아요.")
        elif (DATA/browser_publish.MARKER).exists():
            browser_publish.publish(DATA, ROOT)
        elif (DATA/"pages-token.xml").is_file():
            result = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                     "-File", str(ROOT/"pages.ps1")], check=False)
            if result.returncode:
                print("로컬 수집은 완료했어요. 사이트 게시 상태는 사이트업데이트.txt에서 확인하세요.")
        # 내 채널 분석은 공개 리포트와 분리: PC 원본 + 암호화본만 별도 저장소에 올려요.
        import my_channel
        private=my_channel.update(ROOT, DATA, NOW)
        if private is not None:
            print("내 채널 분석:", {True:"비공개 사이트 업로드 완료", False:"내채널사이트업데이트.txt 확인"}[private], "· PC 원본:", DATA/my_channel.LOCAL_REPORT)
    if not args.silent:
        webbrowser.open(REPORT.as_uri())
    print("리포트:",REPORT)


if __name__=="__main__":
    main()

