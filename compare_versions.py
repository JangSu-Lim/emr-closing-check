# -*- coding: utf-8 -*-
r"""
마감검수 이전 버전 ↔ 새 버전 판정 결과 비교 (엑셀)
---------------------------------------------------------------
같은 기간·같은 데이터로 두 버전의 판정을 각각 돌려서, 무엇이 바뀌었는지 엑셀로 저장한다.
 - 이전 버전: 백업 폴더(기본 26.10.26)의 emr_core.py
 - 새 버전  : 서버 폴더의 emr_core.py (지금 서버에서 돌고 있는 것)

실행: 서버 폴더에서
      python compare_versions.py
      → 조회 기간과 백업 폴더명을 물어봄 (엔터 = 기본값)
결과: 서버 폴더에 '판정비교_시작일_종료일.xlsx' 생성 후 자동으로 열림
※ 서버를 끄지 않아도 됨. 검사기록 시스템 조회를 두 번 하므로 기간이 길면 오래 걸림
※ 결과 파일에 차트번호가 들어가므로 서버 PC 안에서만 보고, 외부에 올리지 말 것
"""
import os
import sys
import datetime
import importlib.util

import emr_core as new_core
import emr_server as srv

HERE = os.path.dirname(os.path.abspath(__file__))


def ask(prompt, default):
    v = input(f"{prompt} [{default}]: ").strip()
    return v or default


def load_old_core(folder):
    path = os.path.join(HERE, folder, "emr_core.py")
    if not os.path.exists(path):
        sys.exit(f"이전 버전 파일이 없습니다: {path}")
    spec = importlib.util.spec_from_file_location("emr_core_old", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, path


def items_by_key(core, result):
    """{(차트, 날짜, 분류, 장비/코드): 내용} — 화면 표시 기준으로 통일."""
    out = {}
    for cat, rows in result.items():
        if cat.startswith("_") or not isinstance(rows, list):
            continue
        for tup in rows:
            try:
                p, d, a, b = core._row_to_display(cat, tup)
            except Exception:
                continue
            out[(str(p).strip(), str(d).strip(), cat, str(a))] = str(b or "")
    return out


def cats_at(items, p, d, a=None):
    """같은 환자·날짜가 반대쪽 버전에서 어떻게 판정됐는지 '분류(장비/코드)' 목록.
    장비 표시명이 바뀌는 경우(예: 3D OCT → 3D OCT+Optomap)가 있어 환자·날짜 전체를 보여준다."""
    vals = sorted({f"{k[2]}({k[3]})" for k in items
                   if k[0] == p and k[1] == d and not k[2].startswith("제외")})
    return ", ".join(vals)


def free_keys(result):
    """프리코드 목록 → {(차트, 진료날짜, 코드): (구분, 수술날짜, 할인사유)}"""
    out = {}
    for row in result.get("_free_list", []) or []:
        pno, gubun, vdate, opdate, reason, codes = row
        for c in codes:
            out[(str(pno).strip(), str(vdate), str(c))] = (gubun, opdate or "", reason or "")
    return out


def main():
    today = datetime.date.today().strftime("%Y-%m-%d")
    df = ask("조회 시작일(YYYY-MM-DD)", "2026-09-22")
    dt = ask("조회 종료일(YYYY-MM-DD)", df)
    folder = ask("이전 버전 백업 폴더 (서버 폴더 기준 경로)", r"_백업\26.10.26")

    old_core, old_path = load_old_core(folder)
    print(f"\n이전 버전: {old_path}")
    print(f"새 버전  : {os.path.abspath(new_core.__file__)}")
    print(f"기간     : {df} ~ {dt}\n")

    conn, env = srv._db_conn()
    crm = srv._crm_conn(env)
    inc = sf = dl = None
    if crm is not None:
        inc = new_core.fetch_crm_reservations(df, dt, crm)
        sf = new_core.fetch_surgery_free(df, dt, crm)
        dl = new_core.fetch_dreamlens(df, dt, crm)
        crm.close()

    print("이전 버전 판정 중...")
    old_res, _, _ = old_core.run_analysis(df, dt, env["EXAM_BASE_URL"], conn, inc, sf, dl)
    print("새 버전 판정 중...")
    new_res, _, _ = new_core.run_analysis(df, dt, env["EXAM_BASE_URL"], conn, inc, sf, dl)
    conn.close()

    old_items = items_by_key(old_core, old_res)
    new_items = items_by_key(new_core, new_res)
    confirm_cats = set(old_core.GROUP_CONFIRM) | set(new_core.GROUP_CONFIRM)

    # ---------- 확인필요 변경 ----------
    changes = []
    for k in sorted(set(old_items) | set(new_items)):
        p, d, cat, a = k
        if cat not in confirm_cats:
            continue
        in_old, in_new = k in old_items, k in new_items
        if in_old and not in_new:
            state = "해소(이전에만)"
            other = cats_at(new_items, p, d, a) or "-"
        elif in_new and not in_old:
            state = "새로 생김"
            other = cats_at(old_items, p, d, a) or "-"
        elif old_items[k] != new_items[k]:
            state = "내용 변경"
            other = ""
        else:
            continue
        changes.append([state, p, d, cat, a, old_items.get(k, ""), new_items.get(k, ""), other])
    order = {"새로 생김": 0, "해소(이전에만)": 1, "내용 변경": 2}
    changes.sort(key=lambda r: (order[r[0]], r[3], r[2], r[1]))

    # ---------- 프리코드 변경 ----------
    of, nf = free_keys(old_res), free_keys(new_res)
    free_changes = []
    for k in sorted(set(of) | set(nf)):
        if k in of and k not in nf:
            free_changes.append(["목록에서 빠짐"] + list(k) + list(of[k]))
        elif k in nf and k not in of:
            free_changes.append(["새로 생김"] + list(k) + list(nf[k]))

    # ---------- 엑셀 ----------
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    FONT = Font(name="Arial", size=10)
    BOLD = Font(name="Arial", size=10, bold=True)
    HEAD = PatternFill("solid", fgColor="D9E1F2")
    FILL = {"새로 생김": PatternFill("solid", fgColor="FCE4D6"),
            "해소(이전에만)": PatternFill("solid", fgColor="E2EFDA"),
            "목록에서 빠짐": PatternFill("solid", fgColor="E2EFDA"),
            "내용 변경": PatternFill("solid", fgColor="FFF2CC")}

    def write(ws, header, rows, widths, color_col=0):
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = BOLD, HEAD
        for r in rows:
            ws.append(r)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.font = FONT
            f = FILL.get(row[color_col].value) if color_col is not None else None
            if f:
                for c in row:
                    c.fill = f
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"
        if rows:
            ws.auto_filter.ref = ws.dimensions

    wb = Workbook()

    # 요약
    ws = wb.active
    ws.title = "요약"
    ws["A1"] = f"마감검수 판정 비교 — {df} ~ {dt}"
    ws["A1"].font = Font(name="Arial", size=12, bold=True)
    ws["A2"] = f"이전: {old_path}"
    ws["A3"] = f"새 버전: {os.path.abspath(new_core.__file__)}  /  생성: {today}"
    ws["A4"] = "색: 주황=새로 생김, 초록=해소, 노랑=내용 변경 · 결과에 차트번호 포함 — PC 밖 반출 금지"
    for c in ("A2", "A3", "A4"):
        ws[c].font = FONT
    ws.append([])
    ws.append(["그룹", "분류", "이전 건수", "새 버전 건수", "차이(새-이전)"])
    hdr = ws.max_row
    for c in ws[hdr]:
        c.font, c.fill = BOLD, HEAD
    groups = [("확인필요", new_core.GROUP_CONFIRM), ("참고", new_core.GROUP_INFO),
              ("정상/제외", new_core.GROUP_OK)]
    for gname, cats in groups:
        for cat in cats:
            r = ws.max_row + 1
            ws.append([gname, cat, len(old_res.get(cat, []) or []), len(new_res.get(cat, []) or [])])
            ws.cell(row=r, column=5, value=f"=D{r}-C{r}")
    r = ws.max_row + 1
    ws.append(["프리코드", "프리코드 목록(코드 단위)", len(of), len(nf)])
    ws.cell(row=r, column=5, value=f"=D{r}-C{r}")
    r = ws.max_row + 1
    ws.append(["확인필요", "확인필요 환자·날짜 수",
               len(old_core.build_confirm_by_patient(old_res)),
               len(new_core.build_confirm_by_patient(new_res))])
    ws.cell(row=r, column=5, value=f"=D{r}-C{r}")
    for row in ws.iter_rows(min_row=hdr + 1):
        for c in row:
            c.font = FONT
    for col, w in zip("ABCDE", (12, 30, 12, 14, 14)):
        ws.column_dimensions[col].width = w

    # 확인필요 변경
    write(wb.create_sheet("확인필요_변경"),
          ["변경", "차트번호", "날짜", "분류", "장비/코드", "이전 내용", "새 내용",
           "같은 환자·날짜의 반대쪽 버전 판정"],
          changes, (14, 12, 12, 16, 18, 34, 40, 60))

    # 프리코드 변경
    write(wb.create_sheet("프리코드_변경"),
          ["변경", "차트번호", "진료날짜", "코드", "구분", "수술날짜", "할인사유"],
          free_changes, (14, 12, 12, 10, 10, 12, 30))

    # 전체 확인필요 목록(참고)
    def confirm_rows(core, res):
        return [list(r) for r in core.build_confirm_by_patient(res)]
    write(wb.create_sheet("이전_확인필요"), ["차트번호", "날짜", "대표 문제", "문제유형", "건수"],
          confirm_rows(old_core, old_res), (12, 12, 34, 40, 8), color_col=None)
    write(wb.create_sheet("새버전_확인필요"), ["차트번호", "날짜", "대표 문제", "문제유형", "건수"],
          confirm_rows(new_core, new_res), (12, 12, 34, 40, 8), color_col=None)

    out_dir = os.path.join(HERE, "결과")   # 결과 엑셀은 '결과' 폴더에 모음
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"판정비교_{df.replace('-', '')}_{dt.replace('-', '')}.xlsx")
    wb.save(out)
    print(f"\n확인필요 변경 {len(changes)}건 / 프리코드 변경 {len(free_changes)}건")
    print(f"저장: {out}")
    try:
        os.startfile(out)
    except Exception:
        pass


if __name__ == "__main__":
    main()
