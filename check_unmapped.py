# -*- coding: utf-8 -*-
r"""
미매핑 코드 확인 요청 엑셀 (사용 부서 전달용, 2026-10-30 개정)
---------------------------------------------------------------
마감검수 매핑표에 없는 수납코드·장비를 사용 부서가 쉽게 판단할 수 있게 정리한다.
 - '작성 방법'           : 사용 부서용 안내
 - '1 수납코드 확인'     : 약 코드를 뺀 코드 — 건수, 코드명, 같은 날 주로 함께 한 검사, 전산 제안
 - '2 약 코드(참고)'     : 9자리 숫자 약 코드 — 일괄 '제외' 여부만 확인
 - '3 장비 확인'         : 매핑표에 없는 검사기록 시스템 장비명 — 같은 날 주로 받은 수납코드
환자 정보(차트번호)는 넣지 않으므로 사용 부서에 그대로 전달 가능.

실행: 서버 폴더에서  python check_unmapped.py
결과: '미매핑코드_확인요청_시작일_종료일.xlsx'
"""
import os
import re
from collections import defaultdict, Counter
import emr_core as core
import emr_server as srv

HERE = os.path.dirname(os.path.abspath(__file__))


def ask(prompt, default):
    v = input(f"{prompt} [{default}]: ").strip()
    return v or default


def is_drug(code):
    return bool(re.fullmatch(r"\d{9}", code))


def suggest(code, name):
    """전산 제안 (참고용) — 사용 부서가 최종 판단."""
    n = name or ""
    if code.startswith("FREE"):
        return "무시 (무료코드)"
    if re.fullmatch(r"K00\d\d", code):
        return "제외 (진찰·기본료 계열로 보임)"
    if any(k in n for k in ("진찰", "재진", "초진", "관리료", "처방", "주사", "재료", "약")):
        return "제외 (검사 아님)"
    if any(k in n for k in ("검사", "촬영", "측정", "단층", "안저", "각막", "시야")):
        return "검사코드일 수 있음 — 장비명 확인"
    return ""


def build_workbook(df, dt, pay, names, dev, types=None):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    F = "맑은 고딕"
    thin = Side(style="thin", color="BFBFBF")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    HEAD = PatternFill("solid", fgColor="1F4E78")
    INPUT = PatternFill("solid", fgColor="FFF2CC")   # 사용 부서 입력 칸

    def top(counter, denom, k=3):
        """같은 날 함께 나온 비율 = 그 항목이 있던 날 / 이 코드(장비)가 나온 날."""
        denom = denom or 1
        return ", ".join(f"{n}({min(100, cnt * 100 // denom)}%)" for n, cnt in counter.most_common(k))

    def make(ws, title, guide, header, rows, widths, choices, input_cols):
        ws.sheet_view.showGridLines = False
        ws["A1"] = title
        ws["A1"].font = Font(name=F, size=14, bold=True, color="1F4E78")
        for i, line in enumerate(guide, start=2):
            ws.cell(row=i, column=1, value=line).font = Font(name=F, size=10, color="404040")
        hr = len(guide) + 3
        ws.row_dimensions[hr].height = 32
        for j, h in enumerate(header, 1):
            c = ws.cell(row=hr, column=j, value=h)
            c.font = Font(name=F, size=10, bold=True, color="FFFFFF")
            c.fill = HEAD
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = box
        for i, r in enumerate(rows, start=hr + 1):
            for j, val in enumerate(r, 1):
                c = ws.cell(row=i, column=j, value=val)
                c.font = Font(name=F, size=10)
                c.alignment = Alignment(vertical="center", wrap_text=True,
                                        horizontal="center" if isinstance(val, int) else "left")
                c.border = box
                if j in input_cols:
                    c.fill = INPUT
            ws.row_dimensions[i].height = 30
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w
        ws.freeze_panes = ws.cell(row=hr + 1, column=1)
        if rows and choices:
            col = get_column_letter(input_cols[0])
            dv = DataValidation(type="list", formula1=f'"{choices}"', allow_blank=True)
            ws.add_data_validation(dv)
            dv.add(f"{col}{hr + 1}:{col}{hr + len(rows)}")
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = f"{hr}:{hr}"
        return hr

    wb = Workbook()

    # 작성 방법
    ws0 = wb.active
    ws0.title = "작성 방법"
    ws0.sheet_view.showGridLines = False
    lines = [
        (f"마감검수 미매핑 코드 확인 요청 ({df} ~ {dt})", True),
        ("", False),
        ("마감검수 프로그램의 '검사↔수납 매핑표'에 없는 코드·장비 목록입니다.", False),
        ("지금은 확인필요에 뜨지 않고 '참고' 탭에만 쌓입니다. 정리하면 참고 탭이 깔끔해지고, 검사코드는 누락 확인에 쓰입니다.", False),
        ("", False),
        ("■ 작성은 노란 칸만 해 주시면 됩니다.", True),
        ("1. '1 수납코드 확인' — 노란 칸에서 제외 / 검사코드 / 무시 중 하나 선택", False),
        ("     · 제외: 검사와 무관한 코드 (진찰료·약·재료 등)", False),
        ("     · 검사코드: 특정 검사의 수납코드 → 비고에 장비명 (예: Pentacam, OCT)", False),
        ("     · 무시: 그대로 두어도 됨", False),
        ("     · '같은 날 함께 한 검사'와 '전산 제안'은 참고용입니다. 최종 판단은 사용 부서에서 해 주세요.", False),
        ("2. '2 약 코드(참고)' — 약 코드를 모두 제외해도 되면 맨 아래 노란 칸에 O", False),
        ("3. '3 장비 확인' — 매핑표에 없는 장비가 기존 장비와 같은지, 새로 매핑이 필요한지 선택", False),
        ("", False),
        ("작성 후 관리자에게 이 파일을 회신해 주세요. 이 파일에는 환자 정보가 들어 있지 않습니다.", False),
    ]
    for i, (t, b) in enumerate(lines, 1):
        cell = ws0.cell(row=i, column=1, value=t)
        cell.font = Font(name=F, size=14 if i == 1 else 11, bold=b,
                         color="1F4E78" if b else "202020")
    ws0.column_dimensions["A"].width = 115

    # 1 수납코드
    non_drug = sorted(((c, v) for c, v in pay.items() if not is_drug(c)), key=lambda kv: -kv[1]["rows"])
    rows1 = []
    for i, (c, v) in enumerate(non_drug, 1):
        nm = names.get(c, "")
        rows1.append([i, c, nm or "(이름 없음)", v["rows"], len(v["pts"]),
                      top(v["with"], v["rows"]) or "-", suggest(c, nm), "", ""])
    make(wb.create_sheet("1 수납코드 확인"), f"미매핑 수납코드 ({df} ~ {dt})",
         ["노란 칸 '사용 부서 판단'에서 제외 / 검사코드 / 무시 중 하나를 골라 주세요. 검사코드면 비고에 장비명.",
          "'같은 날 함께 한 검사' = 이 코드를 받은 날 검사기록 시스템에 찍힌 검사(비율). 어느 검사의 코드인지 판단할 때 참고."],
         ["번호", "수납코드", "코드명", "건수", "환자 수", "같은 날 함께 한 검사\n(상위 3, 그 검사가 있던 날 %)",
          "전산 제안(참고)", "사용 부서 판단", "비고\n(검사코드면 장비명)"],
         rows1, (6, 12, 26, 8, 8, 42, 28, 14, 26), "제외,검사코드,무시", [8, 9])

    # 2 약 코드
    drugs = sorted(((c, v) for c, v in pay.items() if is_drug(c)), key=lambda kv: -kv[1]["rows"])
    rows2 = [[i, c, names.get(c, "") or "(이름 없음)", v["rows"], len(v["pts"]), ""]
             for i, (c, v) in enumerate(drugs, 1)]
    ws2 = wb.create_sheet("2 약 코드(참고)")
    hr = make(ws2, f"약 코드 {len(drugs)}종 ({df} ~ {dt})",
              ["9자리 숫자 코드(약 처방)입니다. 검사 수납이 아니므로 모두 '제외'(참고 탭에서도 숨김)로 처리하려고 합니다.",
               "따로 봐야 할 약이 있으면 그 줄 비고에 적어 주세요."],
              ["번호", "약 코드", "약 이름", "건수", "환자 수", "비고"], rows2, (6, 14, 40, 8, 8, 30),
              None, [6])
    r = hr + len(rows2) + 2
    ws2.cell(row=r, column=2, value="약 코드 전체 '제외' 처리해도 될까요? (O / X)").font = Font(name=F, size=11, bold=True)
    c = ws2.cell(row=r, column=4, value="")
    c.fill, c.border = INPUT, box

    # 3 장비
    rows3 = [[i, n, v["rows"], len(v["pts"]), top(v["codes"], v["rows"]) or "-", "", ""]
             for i, (n, v) in enumerate(sorted(dev.items(), key=lambda kv: -kv[1]["rows"]), 1)]
    make(wb.create_sheet("3 장비 확인"), f"매핑표에 없는 검사기록 시스템 장비명 ({df} ~ {dt})",
         ["검사기록 시스템에 찍혔지만 마감검수 매핑표에 없는 장비 이름입니다.",
          "기존 장비와 같음 → 비고에 기존 장비명 / 새 매핑 필요 → 비고에 받아야 할 수납코드 / 제외 = 수납 대상 아님"],
         ["번호", "검사기록 시스템 장비명", "건수", "환자 수", "같은 날 주로 받은 수납코드\n(상위 3, 그 코드를 받은 날 %)",
          "사용 부서 판단", "비고"],
         rows3, (6, 26, 8, 8, 42, 18, 30), "기존 장비와 같음,새 매핑 필요,제외", [6, 7])
    return wb, len(rows1), len(rows2), len(rows3)


def main():
    df = ask("조회 시작일(YYYY-MM-DD)", "2026-09-01")
    dt = ask("조회 종료일(YYYY-MM-DD)", "2026-10-29")

    conn, env = srv._db_conn()
    crm = srv._crm_conn(env)
    inc = sf = dl = None
    if crm is not None:
        inc = core.fetch_crm_reservations(df, dt, crm)
        sf = core.fetch_surgery_free(df, dt, crm)
        dl = core.fetch_dreamlens(df, dt, crm)
        crm.close()
    print("판정 중...")
    result, iri, ocs = core.run_analysis(df, dt, env["EXAM_BASE_URL"], conn, inc, sf, dl)

    day_devs = defaultdict(set)
    for r in iri:
        p = str(r.get("PATIENT_NO") or "").strip()
        s = re.sub(r"\D", "", str(r.get("RECORD_BEGIN_DT") or ""))[:8]
        if len(s) == 8:
            day_devs[(p, f"{s[:4]}-{s[4:6]}-{s[6:]}")].add(str(r.get("CHECKUP_KIND_NM") or "").strip())
    day_codes = defaultdict(set)
    for r in ocs:
        c = (r.get("billing_code") or "").strip().upper()
        day_codes[((r.get("patient_no") or "").strip(), (r.get("visit_date") or "").strip())].add(c)

    pay = defaultdict(lambda: {"rows": 0, "pts": set(), "with": Counter()})
    for t in result.get("정보없음_수납측", []) or []:
        p, d, c = str(t[0]), str(t[1]), str(t[2]).upper()
        v = pay[c]
        v["rows"] += 1
        v["pts"].add(p)
        for dv in day_devs.get((p, d), ()):
            v["with"][dv] += 1

    names = {}
    codes = list(pay)
    cur = conn.cursor()
    for i in range(0, len(codes), 300):
        chunk = codes[i:i + 300]
        ph = ",".join("?" * len(chunk))
        try:
            cur.execute(core.sql_q(f"""
                SELECT UPPER(LTRIM(RTRIM(<<order_sets.item_code>>))) AS c, MAX(LTRIM(RTRIM(<<order_sets.item_name>>))) AS n
                FROM <<order_sets>> WHERE UPPER(LTRIM(RTRIM(<<order_sets.item_code>>))) IN ({ph})
                GROUP BY UPPER(LTRIM(RTRIM(<<order_sets.item_code>>)))"""), chunk)
            for r in cur.fetchall():
                names[r.c] = r.n or ""
        except Exception as e:
            print("코드명 조회 실패(이름 없이 진행):", e)
            break
    conn.close()

    dev = defaultdict(lambda: {"rows": 0, "pts": set(), "codes": Counter()})
    for t in result.get("정보없음_검사측", []) or []:
        p, d, name = str(t[0]), str(t[1]), str(t[2])
        v = dev[name]
        v["rows"] += 1
        v["pts"].add(p)
        for c in day_codes.get((p, d), ()):
            if c not in ("K9001", "K9002") and not is_drug(c):
                v["codes"][c] += 1

    wb, n1, n2, n3 = build_workbook(df, dt, pay, names, dev)
    out_dir = os.path.join(HERE, "결과")   # 결과 엑셀은 '결과' 폴더에 모음
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"미매핑코드_확인요청_{df.replace('-', '')}_{dt.replace('-', '')}.xlsx")
    wb.save(out)
    print(f"\n수납코드 {n1}개 / 약 코드 {n2}개 / 장비 {n3}개 → {out}")
    try:
        os.startfile(out)
    except Exception:
        pass


if __name__ == "__main__":
    main()
