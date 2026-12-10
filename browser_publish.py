"""Publish the report using Git for Windows and the user's GitHub login."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

REMOTE = "https://cisnes1004@github.com/cisnes1004/SwanStudio.git"
SITE = "https://cisnes1004.github.io/SwanStudio/"
MARKER = "github-browser.enabled"


def git_path():
    found = shutil.which("git")
    for candidate in [found, Path.home()/".cache/codex-runtimes/codex-primary-runtime/dependencies/native/git/cmd/git.exe",
                      Path(os.getenv("ProgramFiles", "C:/Program Files"))/"Git/cmd/git.exe"]:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise ValueError("Git for Windows 설치 후 다시 실행하세요. https://git-scm.com/downloads/win")


def git(exe, args, cwd, interactive=False):
    env = os.environ.copy()
    if not interactive:
        env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    options = ["-c","credential.helper=","-c","credential.helper=manager"]
    result = subprocess.run([exe,*options,*args],cwd=cwd,env=env,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,encoding="utf-8",errors="replace",timeout=240)
    if result.returncode:
        output = result.stdout.lower()
        if any(x in output for x in ("gh006","gh013","protected branch","repository rule","pull request")):
            raise ValueError("main 브랜치 규칙이 직접 게시를 거부했습니다. 저장소의 Rules 화면에서 PR 요구 여부를 확인하세요.")
        if "403" in output or "permission" in output or "denied" in output:
            raise ValueError("로그인 계정의 저장소 쓰기 요청이 거부됐습니다. cisnes1004 계정 및 저장소 접근 권한을 확인하세요.")
        if "could not resolve" in output or "unable to access" in output:
            raise ValueError("GitHub에 연결할 수 없습니다. 인터넷 연결 후 다시 시도하세요.")
        raise ValueError("Git 작업 실패 ("+args[0]+"). "+result.stdout.strip()[-700:])
    return result.stdout


def send_report(exe, report, remote=REMOTE):
    # A fresh clone keeps user's working files and uncommitted changes isolated.
    with tempfile.TemporaryDirectory(prefix="swan-pages-") as tmp:
        checkout=Path(tmp)/"site"
        git(exe,["clone","--single-branch","--depth=1","--branch","main",remote,str(checkout)],tmp)
        primary=checkout/"index.html"
        if primary.is_symlink():
            raise ValueError("index.html이 링크여서 업로드 위치를 확인해야 합니다.")
        homepage=primary.read_bytes() if primary.exists() else b""
        def is_radar(content):
            return "<title>시스네의 방송 레이더</title>".encode() in content or b'name="swan-radar-report"' in content
        if not is_radar(report) or b"const reports=" not in report:
            raise ValueError("대시보드열기를 실행해 최근10일.html을 생성하세요.")
        target=primary if is_radar(homepage) or not primary.exists() else checkout/"radar/index.html"
        if target.parent.is_symlink() or target.is_symlink():
            raise ValueError("게시 경로가 링크여서 위치를 확인해야 합니다.")
        changed=[target.relative_to(checkout).as_posix()]
        if target != primary:
            if target.exists() and not is_radar(target.read_bytes()):
                raise ValueError("radar/index.html에 다른 페이지가 있습니다. 파일을 보존했습니다.")
            target.parent.mkdir(exist_ok=True)
            end=homepage.lower().rfind(b"</body>")
            if end>=0 and b"data-swan-radar-link" not in homepage:
                anchor='<p data-swan-radar-link><a href="./radar/">방송 레이더 · 최근 10일 보기</a></p>'.encode()
                primary.write_bytes(homepage[:end]+anchor+homepage[end:])
                changed.append("index.html")
        target.write_bytes(report)
        git(exe,["add","--",*changed],checkout)
        if git(exe,["diff","--cached","--name-only"],checkout).strip():
            git(exe,["-c","user.name=Swan Radar","-c","user.email=cisnes1004@users.noreply.github.com",
                     "commit","-m","Update Swan Radar report"],checkout)
            git(exe,["push","origin","HEAD:refs/heads/main"],checkout)
        return SITE+("radar/" if target!=primary else "")


def publish(data, root, login=False):
    try:
        exe=git_path()
        source=root/"최근10일.html"
        if not source.exists():
            raise ValueError("먼저 대시보드열기.cmd를 실행해 최근10일.html을 생성하세요.")
        if login:
            print("브라우저에서 cisnes1004 계정으로 로그인하세요.",flush=True)
            git(exe,["credential-manager","github","login","--username","cisnes1004","--browser","--force"],root,True)
        address=send_report(exe,source.read_bytes())
        (data/MARKER).write_text("main",encoding="ascii")
        message="GitHub main 확인 완료 · Pages 배포 후 확인: "+address
        success=True
    except (ValueError,OSError,subprocess.TimeoutExpired) as error:
        message="게시 실패 · "+str(error)
        success=False
    (data/"사이트업데이트.txt").write_text(message,encoding="utf-8-sig")
    print(message)
    return success

