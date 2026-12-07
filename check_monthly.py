# -*- coding: utf-8 -*-
r"""
월별 입력 오류·확인 항목 추이 (11/19) — 건수만 출력, 차트번호 없음
 · 확인 필요 환자·날짜를 '입력 오류'(사용 부서가 고칠 것) / '확인 항목'(…확인)으로 나눠 월별로 셈
 · 분류별 건수도 같이 출력 → 어떤 오류가 줄고 느는지 확인
실행: 서버 폴더에서  python check_monthly.py   (서버 끄지 않아도 됨, 달마다 검사기록 시스템 조회라 몇 분 걸림)
결과: 결과\월별추이_YYYYMMDD.xlsx 에도 저장(건수만, 반출 가능)
"""
import os, datetime, calendar, collections
import emr_core as core
import emr_server as srv

HERE = os.path.dirname(os.path.abspath(__file__))
today = datetime.date.today()
start = input("시작 월 [2026-09]: ").strip() or "2026-09"
y, m = map(int, start.split("-"))
months = []
while (y, m) <= (today.year, today.month):
    last = calendar.monthrange(y, m)[1]
    de = datetime.date(y, m, last)
    if de >= today:
        de = today - datetime.timedelta(days=1)
    months.append((f"{y}-{m:02d}", f"{y}-{m:02d}-01", de.isoformat()))
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)

is_chk = lambda t: t.endswith("확인")
rows, cats_all = [], collections.OrderedDict()
for label, df, de in months:
    conn, env = srv._db_conn()
    crm = srv._crm_conn(env)
    inc = sf = dl = None
    if crm is not None:
        inc = core.fetch_crm_reservations(df, de, crm)
        sf = core.fetch_surgery_free(df, de, crm)
        dl = core.fetch_dreamlens(df, de, crm)
        crm.close()
    print(f"{label} ({df}~{de}) 판정 중...")
    res, _, _ = core.run_analysis(df, de, env["EXAM_BASE_URL"], conn, inc, sf, dl)
    conn.close()
    pts = core.build_confirm_by_patient(res)
    err = sum(1 for r in pts if any(not is_chk(t) for t in r[3].split("·") if t))
    chk = sum(1 for r in pts if any(is_chk(t) for t in r[3].split("·") if t))
    days = len({r[1] for r in pts}) or 1
    cnt = {c: len(res.get(c, []) or []) for c in core.GROUP_CONFIRM}
    for c in cnt:
        cats_all.setdefault(c, None)
    rows.append((label, df, de, days, err, chk, cnt))

print("\n월      기간                   진료일  입력오류(명·날짜)  하루평균  확인항목  하루평균")
for label, df, de, days, err, chk, _ in rows:
    print(f"{label}  {df}~{de[5:]}   {days:>4}   {err:>8}        {err/days:>5.1f}   {chk:>7}   {chk/days:>5.1f}")
print("\n분류별 건수")
print("분류".ljust(16) + "".join(r[0].rjust(10) for r in rows))
for c in cats_all:
    vals = [r[6].get(c, 0) for r in rows]
    if any(vals):
        print(c.ljust(16) + "".join(str(v).rjust(10) for v in vals))

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook(); ws = wb.active; ws.title = "월별추이"
    ws.append(["월", "시작", "끝", "진료일", "입력 오류(환자·날짜)", "하루 평균", "확인 항목(환자·날짜)", "하루 평균"])
    for label, df, de, days, err, chk, _ in rows:
        ws.append([label, df, de, days, err, round(err / days, 1), chk, round(chk / days, 1)])
    ws.append([])
    ws.append(["분류"] + [r[0] for r in rows])
    for c in cats_all:
        vals = [r[6].get(c, 0) for r in rows]
        if any(vals):
            ws.append([c] + vals)
    for row in ws.iter_rows():
        for cell in row:
            cell.font = Font(name="Arial", size=10, bold=(cell.row == 1))
    os.makedirs(os.path.join(HERE, "결과"), exist_ok=True)
    out = os.path.join(HERE, "결과", f"월별추이_{today:%Y%m%d}.xlsx")
    wb.save(out)
    print(f"\n저장: {out}")
except Exception as e:
    print("엑셀 저장 생략:", e)
