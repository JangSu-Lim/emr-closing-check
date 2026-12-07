# -*- coding: utf-8 -*-
r"""
판정 스위치 시뮬레이션 — 사용 부서 회신 전에 '바꾸면 어떻게 되나' 미리 보기
---------------------------------------------------------------
emr_core.py 의 옵션을 하나씩 켜서 같은 기간을 다시 판정하고, 줄어드는 건을 엑셀로 보여준다.
서버 코드(emr_core.py)의 옵션 값은 바꾸지 않는다(이 스크립트 안에서만 잠깐 켬).

  · CHOJAE_SKIP_EXAM_CRM     : 초재진 — 검사CRM(수술 상담 검사) 방문을 직전 방문 기준에서 제외
  · DRYEYE_SKIP_SURGERY_FREE : 건조증 — 수술 후 프리 기간 고객은 보험 접수여도 상병 체크 제외

실행: 서버 폴더에서  python simulate_options.py
결과: '옵션시뮬_시작일_종료일.xlsx' (차트번호 포함 — PC 밖 반출 금지)
"""
import os
import emr_core as core
import emr_server as srv

HERE = os.path.dirname(os.path.abspath(__file__))
# 확정값(현재 서버 동작, 2026-10-30) — 시뮬레이션의 '기준'
DEFAULTS = {"CHOJAE_SKIP_EXAM_CRM": False, "CHOJAE_SKIP_EXAM_CRM_MODE": "항상",
            "DRYEYE_SKIP_SURGERY_FREE": True, "DRUG_INCLUDE_FREE84": False,
            "INS_GROUP_MODE": "묶음",
            "OCT_ANY_CODE_OK": True, "K5M_E9006_ONLY": True,
            "SLITLAMP_OPTIONAL": False, "ALSCAN_DREAMLENS_OK": False,
            "OCT_RULE_1030": True, "K5M_RULE_1030": True, "ALSCAN_RULE_1030": True}
# 기준에서 하나씩 바꿔 봄 (바꿀 설정, 볼 분류들, 이름)
#  - 10/30 규칙을 9/27 완화 규칙으로 되돌리면 어떻게 되나 = 10/30 규칙이 만든 변화의 역방향
OPTIONS = [
    ({"INS_GROUP_MODE": "유형별"}, ["초재진오류"], "보험유형 21·31 따로"),
    ({"OCT_RULE_1030": False}, ["수납누락", "옵토맵확인", "망막급여확인"], "OCT 10.27 완화규칙으로"),
    ({"K5M_RULE_1030": False}, ["수납누락", "MEIBO확인"], "K5M 10.27 완화규칙으로"),
    ({"SLITLAMP_OPTIONAL": True}, ["수납누락"], "Slitlamp 수납 선택으로"),
    ({"ALSCAN_RULE_1030": False, "ALSCAN_DREAMLENS_OK": True}, ["수납누락", "드림렌즈신규확인"],
     "AL-SCAN 10.27 완화규칙으로"),
]


def ask(prompt, default):
    v = input(f"{prompt} [{default}]: ").strip()
    return v or default


def keys(result, cats):
    """{(차트, 날짜, 분류, 장비/코드): 내용}"""
    out = {}
    for cat in cats:
        for t in result.get(cat, []) or []:
            out[(str(t[0]).strip(), str(t[1]).strip(), cat, str(t[2]))] = str(t[3]) if len(t) > 3 else ""
    return out


def main():
    df = ask("조회 시작일(YYYY-MM-DD)", "2026-09-01")
    dt = ask("조회 종료일(YYYY-MM-DD)", "2026-10-27")

    conn, env = srv._db_conn()
    crm = srv._crm_conn(env)
    inc = sf = dl = None
    if crm is not None:
        inc = core.fetch_crm_reservations(df, dt, crm)
        sf = core.fetch_surgery_free(df, dt, crm)
        dl = core.fetch_dreamlens(df, dt, crm)
        crm.close()

    def run():
        r, _, _ = core.run_analysis(df, dt, env["EXAM_BASE_URL"], conn, inc, sf, dl)
        return r

    for k, v in DEFAULTS.items():
        setattr(core, k, v)
    print("기준(현재 확정값) 판정 중...")
    base = run()

    sheets = []
    summary = []
    for settings, cat, label in OPTIONS:
        for k, v in settings.items():
            setattr(core, k, v)
        print(f"{label} 판정 중...")
        res = run()
        for k, v in DEFAULTS.items():
            setattr(core, k, v)
        b, n = keys(base, cat), keys(res, cat)
        gone = sorted(set(b) - set(n))
        added = sorted(set(n) - set(b))
        summary.append([label, "·".join(cat), len(b), len(n), len(gone), len(added)])
        rows = [["사라짐", k[0], k[1], k[2], k[3], b[k]] for k in gone] + \
               [["새로 생김", k[0], k[1], k[2], k[3], n[k]] for k in added]
        sheets.append((label.replace(":", "").replace(" ", "_")[:28], rows))
    conn.close()

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    bold = Font(name="Arial", size=10, bold=True)
    font = Font(name="Arial", size=10)
    head = PatternFill("solid", fgColor="D9E1F2")

    wb = Workbook()
    ws = wb.active
    ws.title = "요약"
    ws.append([f"판정 스위치 시뮬레이션 — {df} ~ {dt} (기준 = 현재 확정값, 서버 설정은 바뀌지 않음)"])
    ws["A1"].font = Font(name="Arial", size=12, bold=True)
    ws.append([])
    ws.append(["바꿔 본 설정", "분류", "현재 건수", "바꾼 뒤 건수", "사라지는 건", "새로 생기는 건"])
    for c in ws[3]:
        c.font, c.fill = bold, head
    for r in summary:
        ws.append(r)
    for row in ws.iter_rows(min_row=4):
        for c in row:
            c.font = font
    for col, w in zip("ABCDEF", (32, 16, 12, 12, 12, 14)):
        ws.column_dimensions[col].width = w

    for title, rows in sheets:
        s = wb.create_sheet(title)
        s.append(["변경", "차트번호", "날짜", "분류", "장비/코드", "내용"])
        for c in s[1]:
            c.font, c.fill = bold, head
        for r in rows:
            s.append(r)
        for row in s.iter_rows(min_row=2):
            for c in row:
                c.font = font
        for i, w in enumerate((10, 12, 12, 14, 20, 50), 1):
            s.column_dimensions[get_column_letter(i)].width = w
        s.freeze_panes = "A2"

    out_dir = os.path.join(HERE, "결과")   # 결과 엑셀은 '결과' 폴더에 모음
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"옵션시뮬_{df.replace('-', '')}_{dt.replace('-', '')}.xlsx")
    wb.save(out)
    print()
    for r in summary:
        print(f"  {r[0]}: {r[2]} → {r[3]}건 (사라짐 {r[4]}, 새로 생김 {r[5]})")
    print(f"저장: {out}")
    try:
        os.startfile(out)
    except Exception:
        pass


if __name__ == "__main__":
    main()
