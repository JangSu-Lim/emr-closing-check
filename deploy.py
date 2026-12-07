# -*- coding: utf-8 -*-
"""
EMR 마감검수 - 배포 스크립트 (한글 경로 안전)
  build_client\\emr_client.exe 를 공유폴더에 복사하고 version.txt 를 +1 한다.
  실행:  python deploy.py    (또는 deploy.bat 더블클릭)
"""
import os
import shutil
import sys

SHARED = ""   # 배포할 공유폴더 경로(UNC). 운영 전에 채운다
BUILT = os.path.join("build_client", "emr_client.exe")
MAP = "exam_emr_mapping.csv"


def main():
    print("=" * 50)
    print("  EMR client 배포")
    print("=" * 50)

    # 1) 빌드 파일 확인
    if not os.path.exists(BUILT):
        print(f"[중단] 빌드 파일 없음: {BUILT}")
        print("       먼저 build_client.bat 으로 빌드하세요.")
        return 1
    # 1-1) 2026-11-19 추가: 빌드가 소스보다 오래됐으면 중단 (11/16 v14 때 빌드 없이 예전 exe가 배포됨)
    import datetime as _dt
    t_exe = os.path.getmtime(BUILT)
    t_src = os.path.getmtime("emr_client.py") if os.path.exists("emr_client.py") else 0
    fmt = lambda t: _dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")
    if t_exe < t_src:
        print(f"[중단] 빌드 exe({fmt(t_exe)})가 소스 emr_client.py({fmt(t_src)})보다 오래됨")
        print("       build_client.bat 으로 다시 빌드한 뒤 배포하세요.")
        return 1
    print(f"[1] 빌드 파일 확인: OK ({os.path.getsize(BUILT):,} bytes, 빌드 {fmt(t_exe)})")

    # 2) 공유폴더 확인
    if not SHARED:
        print("[중단] deploy.py 의 SHARED(배포할 공유폴더 경로)를 먼저 채우세요.")
        return 1
    if not os.path.isdir(SHARED):
        print(f"[중단] 공유폴더 접근 불가:\n       {SHARED}")
        return 1
    print("[2] 공유폴더 접근: OK")

    # 3) exe 복사
    dst_exe = os.path.join(SHARED, "emr_client_latest.exe")
    try:
        shutil.copy2(BUILT, dst_exe)
        print(f"[3] exe 복사: OK -> {dst_exe}")
    except Exception as e:
        print(f"[중단] exe 복사 실패: {e}")
        print("       (공유폴더의 exe가 실행 중이면 닫고 다시 시도)")
        return 1

    # 4) 매핑표 복사 — 2026-11-19: 공유폴더 매핑표가 더 최신이면 덮어쓰지 않음
    try:
        dst_map = os.path.join(SHARED, MAP)
        if os.path.exists(dst_map) and os.path.getmtime(dst_map) > os.path.getmtime(MAP):
            print("[4] 매핑표: 공유폴더 것이 더 최신이라 덮어쓰지 않음 → 서버 폴더 매핑표를 공유폴더 것으로 맞추세요")
        else:
            shutil.copy2(MAP, dst_map)
            print("[4] 매핑표 복사: OK")
    except Exception as e:
        print(f"[경고] 매핑표 복사 실패: {e}")

    # 5) version.txt +1
    vpath = os.path.join(SHARED, "version.txt")
    try:
        cur = 0
        if os.path.exists(vpath):
            txt = open(vpath, encoding="utf-8").read().strip()
            cur = int(txt) if txt.isdigit() else 0
        with open(vpath, "w", encoding="utf-8") as f:
            f.write(str(cur + 1))
        print(f"[5] version: {cur} -> {cur + 1}")
    except Exception as e:
        print(f"[경고] version 갱신 실패: {e}")

    print("=" * 50)
    print("  [완료] 배포 성공")
    print("=" * 50)
    return 0


if __name__ == "__main__":
    rc = main()
    input("\n계속하려면 Enter...")
    sys.exit(rc)
