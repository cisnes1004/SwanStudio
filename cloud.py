"""GitHub Actions(클라우드)용 실행 진입점. PC가 꺼져 있어도 공개 리포트를 수집·생성해요.
full: 전체 수집 + 최근10일.html 생성 / slot: 치지직 시간대 기록만.
내 채널(비공개) 분석은 여기서 실행하지 않아요."""
import sys

import run

mode = (sys.argv[1] if len(sys.argv) > 1 else "full").strip() or "full"
print(f"Swan Radar 클라우드 실행 · {mode} · {run.NOW:%Y-%m-%d %H:%M KST}", flush=True)
if mode == "slot":
    run.collect_slot()
    print("치지직 시간대 기록 저장 (수집 시간대를 벗어나면 건너뛰어요)")
else:
    run.collect()
    print("리포트 생성:", run.ROOT / "최근10일.html")
