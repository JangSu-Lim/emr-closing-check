# -*- coding: utf-8 -*-
r"""
마감검수 서버 폴더 정리
---------------------------------------------------------------
· 파일을 '옮기기'만 한다. 지우는 것은 없다.
· 실행하면 먼저 정리 계획을 보여주고, y 를 입력해야 실제로 옮긴다.
· 서버(emr_server.py)가 켜져 있어도 실행 가능 — 서버가 쓰는 파일은 건드리지 않는다.

정리 후 구조
  (루트)        서버·빌드·배포에 필요한 파일 + 운영 도구 .py  ← 그대로
  결과\         도구가 만든 엑셀 (판정비교·누락진단·확인필요진단·옵션시뮬·미매핑코드)
  _백업\        날짜 폴더 백업 (예: 26.10.26)
  _보관\        한 번 쓰고 끝난 스크립트, 빌드 오류 보고서 등
  build_client\ 빌드 결과 (그대로)
"""
import os
import re
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))

# 루트에 반드시 남길 것 (옮기지 않음)
KEEP = {
    "emr_core.py", "emr_server.py", "emr_client.py", ".env", "exam_emr_mapping.csv",
    "build_client.bat", "deploy.bat", "deploy.py",
    "start_server.bat", "server_access.log",
    "tests_emr.py", "compare_versions.py", "check_missing.py", "check_unmapped.py",
    "simulate_options.py", "organize_results.py",
}
KEEP_DIRS = {"build_client", "__pycache__", "결과", "_백업", "_보관", "_archive"}

RESULT_PAT = re.compile(r"^(판정비교|누락진단|확인필요진단|옵션시뮬|미매핑코드).*\.xlsx$")
ONEOFF = {"Check 0922.py", "check_0922.py", "check_ilban_bohum.py", "find_discount.py",
          "nuitka-crash-report.xml"}
DATE_DIR = re.compile(r"^\d{2}\.\d{2}\.\d{2}$")        # 26.10.26 같은 백업 폴더


def plan():
    moves = []
    for name in sorted(os.listdir(HERE)):
        path = os.path.join(HERE, name)
        if os.path.isdir(path):
            if name in KEEP_DIRS:
                continue
            if DATE_DIR.match(name):
                moves.append((name, "_백업"))
            continue
        if name in KEEP:
            continue
        if RESULT_PAT.match(name):
            moves.append((name, "결과"))
        elif name in ONEOFF or re.match(r"^emr_core\.(bak|orig).*\.py$", name):
            moves.append((name, "_보관"))
    return moves


def main():
    moves = plan()
    others = [n for n in sorted(os.listdir(HERE))
              if n not in KEEP and n not in KEEP_DIRS and n not in {m[0] for m in moves}
              and not os.path.isdir(os.path.join(HERE, n))]
    if not moves:
        print("옮길 파일이 없습니다. 이미 정리돼 있습니다.")
    else:
        print("=== 정리 계획 (옮기기만, 삭제 없음) ===")
        for name, dest in moves:
            print(f"  {name:45s} → {dest}\\")
    if others:
        print("\n=== 규칙에 없는 파일 (그대로 둠 — 필요하면 직접 정리) ===")
        for n in others:
            print("  ", n)
    if not moves:
        return
    if input("\n위대로 옮길까요? (y/n): ").strip().lower() != "y":
        print("취소했습니다.")
        return
    for name, dest in moves:
        os.makedirs(os.path.join(HERE, dest), exist_ok=True)
        target = os.path.join(HERE, dest, name)
        if os.path.exists(target):
            base, ext = os.path.splitext(name)
            target = os.path.join(HERE, dest, f"{base}_중복{ext}")
        try:
            shutil.move(os.path.join(HERE, name), target)
            print(f"  옮김: {name} → {dest}\\")
        except Exception as e:
            print(f"  건너뜀(사용 중일 수 있음): {name} — {e}")
    print("\n완료. 도구가 만드는 엑셀은 앞으로 '결과' 폴더에 저장됩니다.")


if __name__ == "__main__":
    main()
