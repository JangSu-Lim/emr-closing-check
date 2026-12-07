# -*- coding: utf-8 -*-
r"""
확인필요 재검토용 진단 (기간 지정) — 기본 수납 3종, 'all' 입력 시 확인필요 전체
---------------------------------------------------------------
사용 부서 확인이 끝난 기간(예: 9월)에 아직 남는 건을 하나씩 원자료와 함께 엑셀로 뽑는다.
건별로 그날 검사기록 시스템 장비 / 그날 수납 / 앞뒤 7일 수납 / 매핑표 기대코드 / CRM 예약 / 접수 정보를 보여준다.

실행: 서버 폴더에서  python check_missing.py
결과: 서버 폴더에 '누락진단_시작일_종료일.xlsx' → 이 파일을 올려주세요.
※ 차트번호 포함 — 서버 PC 밖으로 반출 금지
"""
import os
import re
import datetime
import emr_core as core
import emr_server as srv

HERE = os.path.dirname(os.path.abspath(__file__))
CATS_BILL = ["수납누락", "검사기록없음", "초과청구"]


def ask(prompt, default):
    v = input(f"{prompt} [{default}]: ").strip()
    return v or default


def ymd_of(v):
    """검사기록 시스템 날짜값 → 'YYYY-MM-DD' (형식이 달라도 숫자 8자리 기준)."""
    s = re.sub(r"\D", "", str(v or ""))[:8]
    return f"{s[:4]}-{s[4:6]}-{s[6:]}" if len(s) == 8 else ""


def main():
    df = ask("조회 시작일(YYYY-MM-DD)", "2026-09-01")
    dt = ask("조회 종료일(YYYY-MM-DD)", "2026-09-30")
    scope = ask("대상 (엔터=수납 3종 / all=확인필요 전체)", "")
    CATS = list(core.GROUP_CONFIRM) if scope.lower() == "all" else CATS_BILL

    conn, env = srv._db_conn()
    crm = srv._crm_conn(env)
    inc = sf = dl = None
    if crm is not None:
        inc = core.fetch_crm_reservations(df, dt, crm)
        sf = core.fetch_surgery_free(df, dt, crm)
        dl = core.fetch_dreamlens(df, dt, crm)
    print("판정 중...")
    result, iri, ocs = core.run_analysis(df, dt, env["EXAM_BASE_URL"], conn, inc, sf, dl)
    device_to_codes, code_set, free_codes, _, _ = core.load_mapping()

    # 검사기록 시스템: (환자, 날짜) -> 장비명 목록(원본 이름)
    iri_map = {}
    for r in iri:
        p = str(r.get("PATIENT_NO") or "").strip()
        d = ymd_of(r.get("RECORD_BEGIN_DT"))
        iri_map.setdefault((p, d), []).append(str(r.get("CHECKUP_KIND_NM") or "").strip())

    cur = conn.cursor()
    ccur = crm.cursor() if crm is not None else None

    rows = []
    items = []
    for cat in CATS:
        for tup in result.get(cat, []) or []:
            p, d, a, b = core._row_to_display(cat, tup)
            items.append((cat, str(p).strip(), str(d).strip(), str(a), str(b or "")))
    print(f"대상 {len(items)}건 원자료 조회 중...")

    for cat, p, d, a, b in items:
        # 그날 + 앞뒤 7일 수납
        cur.execute(core.sql_q("""
            SELECT CONVERT(char(10), <<billing_items.visit_date>>, 23) AS d, LTRIM(RTRIM(<<billing_items.order_code>>)) AS c, <<billing_items.pay_type>> AS t
            FROM <<billing_items>>
            WHERE LTRIM(RTRIM(<<billing_items.patient_no>>)) = ?
              AND <<billing_items.visit_date>> >= DATEADD(day, -7, ?) AND <<billing_items.visit_date>> < DATEADD(day, 8, ?)
            ORDER BY <<billing_items.visit_date>>"""), (p, d, d))
        same, other = [], []
        for r in cur.fetchall():
            tag = f"{(r.c or '').upper()}(유형{r.t})"
            (same if r.d == d else other).append(tag if r.d == d else f"{r.d[5:]} {tag}")
        # 접수
        cur.execute(core.sql_q("""
            SELECT LTRIM(RTRIM(<<visits.insurance_kind>>)) k, LTRIM(RTRIM(<<visits.first_visit_flag>>)) f,
                   LTRIM(RTRIM(<<visits.visit_type>>)) tp, LTRIM(RTRIM(ISNULL(<<visits.visit_subtype>>,''))) rc
            FROM <<visits>> WHERE LTRIM(RTRIM(<<visits.patient_no>>)) = ? AND LTRIM(RTRIM(<<visits.visit_ymd>>)) = ?"""),
                    (p, d.replace("-", "")))
        reg = ", ".join(f"보험유형{r.k}/초재진{r.f}/TP{r.tp}" + (f"/{r.rc}" if r.rc else "")
                        for r in cur.fetchall())
        # CRM 예약 (앞뒤 7일) — 날짜 범위는 파이썬에서 계산해 문자열로 비교
        _d = datetime.date.fromisoformat(d)
        lo = (_d - datetime.timedelta(days=7)).isoformat()
        hi = (_d + datetime.timedelta(days=8)).isoformat()
        crm_txt = ""
        if ccur is not None:
            try:
                ccur.execute(core.sql_q("""
                    SELECT CONVERT(char(10), <<reservations.reserve_date>>, 23) d, <<reservations.reserve_type>> f, <<reservations.reserve_kind>> j,
                           <<reservations.reserve_state>> s, ISNULL(<<reservations.operation_right>>,'') o_r, ISNULL(<<reservations.operation_left>>,'') o_l
                    FROM <<reservations>> WHERE LTRIM(RTRIM(<<reservations.customer_no>>)) = ?
                      AND <<reservations.reserve_date>> >= ? AND <<reservations.reserve_date>> < ?
                    ORDER BY <<reservations.reserve_date>>"""), (p, lo, hi))
                crm_txt = " / ".join(
                    f"{r.d[5:]} {r.f}{('-' + str(r.j)) if r.j else ''} {r.s or ''}"
                    + (f" 수술:{(r.o_r or '').strip()}|{(r.o_l or '').strip()}"
                       if (r.o_r or '').strip() or (r.o_l or '').strip() else "")
                    for r in ccur.fetchall())
            except Exception as e:
                crm_txt = f"(조회 실패: {e})"
        # 그날 상병 (dx_seq 0 = 주상병)
        cur.execute(core.sql_q("""
            SELECT <<diagnoses.dx_seq>> AS i, LTRIM(RTRIM(<<diagnoses.dx_code>>)) AS dx FROM <<diagnoses>>
            WHERE LTRIM(RTRIM(<<diagnoses.patient_no>>)) = ? AND <<diagnoses.visit_date>> >= ? AND <<diagnoses.visit_date>> < DATEADD(day, 1, ?)
            ORDER BY <<diagnoses.dx_seq>>"""), (p, d, d))
        dx_txt = ", ".join(f"{r.i}:{r.dx}" for r in cur.fetchall())
        # 직전 접수 이력 (최근 6건, 초재진 확인용)
        cur.execute(core.sql_q("""
            SELECT TOP 6 LTRIM(RTRIM(<<visits.visit_ymd>>)) AS md, LTRIM(RTRIM(<<visits.insurance_kind>>)) AS k,
                   LTRIM(RTRIM(<<visits.first_visit_flag>>)) AS f, LTRIM(RTRIM(ISNULL(<<visits.visit_type>>,''))) AS tp
            FROM <<visits>> WHERE LTRIM(RTRIM(<<visits.patient_no>>)) = ? AND LTRIM(RTRIM(<<visits.visit_ymd>>)) < ?
            ORDER BY <<visits.visit_ymd>> DESC"""), (p, d.replace("-", "")))
        hist_txt = " | ".join(f"{r.md[2:4]}-{r.md[4:6]}-{r.md[6:]} {'일반' if r.k == '00' else '보험'}{r.k}/{r.f}/{r.tp}"
                              for r in cur.fetchall())
        # 매핑표 기대코드
        key = core._canon_dev(re.sub(r"\(.*?\)", "", a.split("+")[0]).strip()) if a else ""
        expect = ", ".join(sorted(device_to_codes.get(key, set()))) if cat != "검사기록없음" else ""
        rows.append([cat, p, d, a, b,
                     ", ".join(iri_map.get((p, d), [])),
                     ", ".join(same), expect, " | ".join(other), reg, crm_txt,
                     "O" if core._is_surgery_free(p, d, sf) else "", dx_txt, hist_txt])

    conn.close()
    if crm is not None:
        crm.close()

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = "재검토대상"
    header = ["분류", "차트번호", "날짜", "장비/코드", "판정 내용", "그날 검사기록 시스템 장비",
              "그날 수납(유형)", "매핑표 기대코드", "앞뒤 7일 수납", "접수(보험유형/초재진/TP)",
              "CRM 예약(앞뒤 7일)", "수술프리", "그날 상병(0=주상병)", "직전 접수 이력(최근 6건)"]
    ws.append(header)
    for c in ws[1]:
        c.font = Font(name="Arial", size=10, bold=True)
        c.fill = PatternFill("solid", fgColor="D9E1F2")
    for r in rows:
        ws.append(r)
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.font = Font(name="Arial", size=10)
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for i, w in enumerate((10, 10, 11, 16, 22, 30, 40, 18, 50, 26, 40, 8, 26, 60), 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    tag = "확인필요진단" if scope.lower() == "all" else "누락진단"
    out_dir = os.path.join(HERE, "결과")   # 결과 엑셀은 '결과' 폴더에 모음
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{tag}_{df.replace('-', '')}_{dt.replace('-', '')}.xlsx")
    wb.save(out)
    print(f"\n{len(rows)}건 저장: {out}")
    try:
        os.startfile(out)
    except Exception:
        pass


if __name__ == "__main__":
    main()
