# -*- coding: utf-8 -*-
"""
EMR 마감검수 - 코어 모듈 (엔진 + 뷰)
  대사 로직·매핑·화면데이터 가공. 서버(emr_server.py)에서만 사용한다.
  ※ 이 파일은 서버 PC에만 두고, 사용자 PC에는 배포하지 않는다.
"""

# ==================== [1] 엔진 (대사 로직) ====================
import re
import csv
import json
import os
import sys
from collections import defaultdict

# =====================================================================
# 데이터 파일 경로 (공유폴더 우선)
#   매핑표(exam_emr_mapping.csv)와 .env 를 아래 공유폴더에서 먼저 찾는다.
#   → 공유폴더의 매핑표만 고치면 모든 PC에 즉시 반영(공유폴더 운영).
#   공유폴더에 없으면 exe 폴더 → 내장본 순으로 폴백한다.
# =====================================================================
SHARED_DIR = ""   # 공유폴더 경로(UNC). 비우면 공유폴더를 쓰지 않고 프로그램 폴더에서 찾는다

def _base_dir():
    """실행 위치(빌드된 exe면 exe 폴더, 아니면 스크립트 폴더)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

def _resolve_path(filename):
    """공유폴더 → exe폴더 → 내장본(_MEIPASS) → 파일명 순으로 실제 경로 반환."""
    # 1) 공유폴더
    try:
        shared = os.path.join(SHARED_DIR, filename) if SHARED_DIR else ""
        if shared and os.path.exists(shared):
            return shared
    except Exception:
        pass
    # 2) exe/스크립트 폴더
    local = os.path.join(_base_dir(), filename)
    if os.path.exists(local):
        return local
    # 3) PyInstaller 내장본
    mei = getattr(sys, "_MEIPASS", None)
    if mei:
        bundled = os.path.join(mei, filename)
        if os.path.exists(bundled):
            return bundled
    # 4) 최후: 현재 작업폴더 기준 파일명
    return filename


# =====================================================================
# DB 구조 매핑 (테이블·컬럼 이름)
#   SQL 안의 <<논리이름>> 을 실제 테이블·컬럼 이름으로 바꿔 실행한다.
#   기본값은 일반 이름이다. 사용하는 EMR·CRM 구조에 맞추려면
#   schema_map.json 에 바꿀 키만 적는다(예: {"billing_items": "MY_BILLING_TABLE"}).
#   schema_map.json 은 공유폴더 → 프로그램 폴더 순으로 찾는다.
# =====================================================================
SCHEMA_DEFAULT = {
    # doctor_notes_extra
    "doctor_notes_extra": "doctor_notes_extra",
    # doctor_notes
    "doctor_notes": "doctor_notes",
    # billing_items
    "billing_items": "billing_items",
    # visits
    "visits": "visits",
    # diagnoses
    "diagnoses": "diagnoses",
    # chart_images
    "chart_images": "chart_images",
    # order_sets
    "order_sets": "order_sets",
    # payments
    "payments": "payments",
    # reservations
    "reservations": "reservations",
    # billing_items
    "billing_items.patient_no": "patient_no",
    "billing_items.visit_date": "visit_date",
    "billing_items.order_code": "order_code",
    "billing_items.pay_type": "pay_type",
    # visits
    "visits.patient_no": "patient_no",
    "visits.visit_ymd": "visit_ymd",
    "visits.first_visit_flag": "first_visit_flag",
    "visits.insurance_kind": "insurance_kind",
    "visits.visit_type": "visit_type",
    "visits.visit_subtype": "visit_subtype",
    # diagnoses
    "diagnoses.patient_no": "patient_no",
    "diagnoses.visit_date": "visit_date",
    "diagnoses.dx_code": "dx_code",
    "diagnoses.dx_seq": "dx_seq",
    # chart_images
    "chart_images.patient_no": "patient_no",
    "chart_images.in_date": "in_date",
    "chart_images.category_id": "category_id",
    # doctor_notes
    "doctor_notes.patient_no": "patient_no",
    "doctor_notes.visit_date": "visit_date",
    "doctor_notes.note_text": "note_text",
    "doctor_notes.note_group": "note_group",
    # order_sets
    "order_sets.item_code": "item_code",
    "order_sets.item_name": "item_name",
    "order_sets.group_code": "group_code",
    # payments
    "payments.patient_no": "patient_no",
    "payments.pay_date": "pay_date",
    "payments.discount_reason": "discount_reason",
    # reservations
    "reservations.customer_no": "customer_no",
    "reservations.reserve_date": "reserve_date",
    "reservations.reserve_type": "reserve_type",
    "reservations.reserve_kind": "reserve_kind",
    "reservations.reserve_state": "reserve_state",
    "reservations.operation_right": "operation_right",
    "reservations.operation_left": "operation_left",
}


def _load_schema(path=None):
    schema = dict(SCHEMA_DEFAULT)
    if path is None:
        path = _resolve_path("schema_map.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            custom = json.load(f)
        unknown = sorted(k for k in custom if k not in SCHEMA_DEFAULT and not k.startswith("_"))
        if unknown:
            raise KeyError(f"schema_map.json 에 알 수 없는 키: {unknown}")
        schema.update({k: v for k, v in custom.items() if not k.startswith("_")})
    return schema


SCHEMA = _load_schema()
_SQL_TOKEN = re.compile(r"<<([\w.]+)>>")


def sql_q(text):
    """SQL 안의 <<논리이름>> 을 SCHEMA 의 실제 이름으로 바꾼다."""
    return _SQL_TOKEN.sub(lambda m: SCHEMA[m.group(1)], text)

# =====================================================================
# 장비명 정규화 / 별칭
#   검사기록 시스템 실제 데이터와 매핑표의 표기가 달라도 매칭되도록 처리.
#   예) Optomap vs OPTOMAP, EM4000 vs EM-4000, 제조사별 OCT 표기 vs 3D OCT
#   새 별칭이 필요하면 DEVICE_ALIAS 에 "실제표기": "매핑표 장비명" 으로 추가.
# =====================================================================
DEVICE_ALIAS = {
    "SDOCT": "3D OCT",
    "DRIOCT": "3D OCT",
    "DRIOCTA": "3D OCT",
    "DRIOCTM": "3D OCT",
    # --- 2026-07 현업 담당자 검수 확인 반영 ---
    "DOCT": "3D OCT",           # 검사기록 시스템 'D OCT' → 3D OCT
    "IVUE": "OCT-PACHY",        # 검사기록 시스템 'IVUE' → OCT-PACHY
    "PENTACAM": "Pentacam HR",  # 검사기록 시스템 'Pentacam' → Pentacam HR
    "PERIMETER": "GPA Perimeter",  # 검사기록 시스템 'Perimeter' → GPA Perimeter
    # --- 2026-09 사용 부서 2차 회신 반영 ---
    "HDANALYZER": "OQAS",          # HD analyzer = OQAS 동일장비(빛산란) → E9008
}

def _norm_dev(name):
    """대소문자·공백·하이픈·언더바 차이를 무시한 비교키 생성."""
    if not name:
        return ""
    s = str(name).upper()
    for ch in (" ", "-", "_", ".", "(", ")"):
        s = s.replace(ch, "")
    return s

def _canon_dev(name):
    """별칭까지 적용한 최종 비교키."""
    key = _norm_dev(name)
    if key in DEVICE_ALIAS:
        key = _norm_dev(DEVICE_ALIAS[key])
    return key


# =====================================================================
# [1] 매핑표 로드
# =====================================================================
DEVICE_DISPLAY = {}   # 정규화키 -> 표시용 장비명


def load_mapping(path=None):
    """
    매핑표 로드. 반환:
      device_to_codes : 장비명 -> 기대 수납코드 집합 (제외대상 제외)
      code_set        : 검사 관련 수납코드 전체 (대사 대상)
      free_codes      : 무료 코드 집합 (fee_type=무료)
      exclude_codes   : 제외대상 코드 -> 사유 (검사기록 시스템 업로드 없음/원내장비 없음 등)
      exclude_devices : 제외대상 장비(정규화키) -> 사유 (수납코드 미입력 장비 등)
    """
    if path is None:
        path = _resolve_path("exam_emr_mapping.csv")
    device_to_codes = defaultdict(set)
    code_set, free_codes = set(), set()
    exclude_codes, exclude_devices = {}, {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            dev = (row.get("exam_device") or "").strip()
            code = (row.get("billing_code") or "").strip().upper()
            fee = (row.get("fee_type") or "").strip()
            exc = (row.get("exclude_flag") or "").strip().upper()
            reason = (row.get("exclude_reason") or "").strip()
            # 제외장비: 코드가 없어도 장비명만 있으면 제외 등록(수납없는 장비 대응)
            if exc == "Y" and dev and dev != "해당없음":
                exclude_devices[_canon_dev(dev)] = reason or "제외대상"
                DEVICE_DISPLAY.setdefault(_canon_dev(dev), dev)
            if not code:
                continue
            if exc == "Y":                      # 제외대상 코드
                exclude_codes[code] = reason or "제외대상"
                continue
            if fee == "무료":
                free_codes.add(code)
            code_set.add(code)
            if dev and dev != "해당없음":
                device_to_codes[_canon_dev(dev)].add(code)
                DEVICE_DISPLAY.setdefault(_canon_dev(dev), dev)
    return device_to_codes, code_set, free_codes, exclude_codes, exclude_devices


# =====================================================================
# [2] 검사 데이터 로드 (검사기록 시스템 API)  ← 연동부(골격)
# =====================================================================
def fetch_exam(date_from, date_to, base_url):
    """검사기록 시스템 검사 리스트 API 호출(기간) → datas 리스트 반환."""
    import requests
    params = {
        "date_from": f"{date_from} 00:00:00",
        "date_to":   f"{date_to} 23:59:59",
        "sort": "asc",
        # 대량이면 page/pageSize 페이징 (totalCount 보고 반복)
    }
    r = requests.get(f"{base_url}/REPLACE_WITH_EXAM_LIST_PATH",
                     params=params, timeout=120)
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.json()["datas"]


# =====================================================================
# CRM 예약 필터 (외래/드림렌즈 F,D) — 별도 서버(reservations)
#   이 명단에 있는 (환자번호, 날짜)만 대사 결과에 포함한다.
# =====================================================================
reservationsS_SQL = sql_q("""
SELECT DISTINCT
    LTRIM(RTRIM(<<reservations.customer_no>>))            AS patient_no,
    CONVERT(char(10), <<reservations.reserve_date>>, 23) AS visit_date
FROM <<reservations>>
WHERE <<reservations.reserve_type>> IN ('F','D')
  AND <<reservations.reserve_date>> >= ? AND <<reservations.reserve_date>> < DATEADD(day, 1, ?)
""")

def fetch_crm_reservations(date_from, date_to, crm_conn):
    """
    CRM 예약(외래 F / 드림렌즈 D) (환자번호, 날짜) 집합 반환.
    이 집합에 포함된 (환자, 날짜)만 대사 결과에 남긴다(필터).
    """
    cur = crm_conn.cursor()
    cur.execute(reservationsS_SQL, (date_from, date_to))
    out = set()
    for r in cur.fetchall():
        pno = (r.patient_no or "").strip()
        d = (r.visit_date or "").strip()
        out.add((pno, d))
    return out


# EMR차트누락 판정에서 제외할 (환자,날짜): 드림렌즈(D) + OP/FU(F+JINRYO 6)
CHART_EXCLUDE_SQL = sql_q("""
SELECT DISTINCT
    LTRIM(RTRIM(<<reservations.customer_no>>))            AS patient_no,
    CONVERT(char(10), <<reservations.reserve_date>>, 23) AS visit_date
FROM <<reservations>>
WHERE (<<reservations.reserve_type>> = 'D'
    OR (<<reservations.reserve_type>> = 'F' AND <<reservations.reserve_kind>> = '6'))
  AND <<reservations.reserve_date>> >= ? AND <<reservations.reserve_date>> < DATEADD(day, 1, ?)
""")

def fetch_dreamlens(date_from, date_to, crm_conn):
    """
    EMR차트누락에서 제외할 (환자번호, 날짜) 집합 반환.
    - 드림렌즈: reserve_type='D'
    - OP/FU(수술 후 경과관찰): reserve_type='F' AND reserve_kind='6'
    """
    cur = crm_conn.cursor()
    cur.execute(CHART_EXCLUDE_SQL, (date_from, date_to))
    out = set()
    for r in cur.fetchall():
        pno = (r.patient_no or "").strip()
        d = (r.visit_date or "").strip()
        out.add((pno, d))
    return out


# =====================================================================
# 수술 프리(무료) 기간 — 별도 서버(reservations)
#   reserve_type='O'(수술), reserve_kind 1=수술 2=당일OP 3=재수술,
#   reserve_state I(내원)/H(귀가).
#   조회일 기준 과거로 수술/당일OP=6개월, 재수술=3개월 이내면
#   그 기간의 검사는 프리(기본진료비만) → 검사 수납누락으로 잡지 않는다.
#   구현: 조회기간 종료일(date_to) 기준 뒤로 6개월치 수술 이력을 가져와,
#        환자별 '프리 만료일'을 계산해 둔다.
# =====================================================================
SURGERY_SQL = sql_q("""
SELECT
    LTRIM(RTRIM(<<reservations.customer_no>>))            AS patient_no,
    CONVERT(char(10), <<reservations.reserve_date>>, 23) AS op_date,
    <<reservations.reserve_kind>>                    AS jinryo
FROM <<reservations>>
WHERE <<reservations.reserve_type>> = 'O'
  AND <<reservations.reserve_kind>> IN ('1','2','3')
  AND <<reservations.reserve_state>> IN ('I','H')
  AND <<reservations.reserve_date>> >= DATEADD(month, -6, ?)
  AND <<reservations.reserve_date>> <= ?
""")

def fetch_surgery_free(date_from, date_to, crm_conn):
    """
    수술 프리 기간 정보 반환.
    반환: dict{ 환자번호: [(op_date, free_until, 재수술여부)] }
      free_until = op_date + (재수술 3개월 / 그외 6개월)
    대사 시 (환자, 검사일)이 op_date <= 검사일 <= free_until 에 들면 프리로 간주.
    """
    from datetime import datetime, timedelta
    def _add_months(d, m):
        # 간단 월 덧셈(말일 보정 포함)
        y = d.year + (d.month - 1 + m) // 12
        mo = (d.month - 1 + m) % 12 + 1
        import calendar
        day = min(d.day, calendar.monthrange(y, mo)[1])
        return datetime(y, mo, day)

    cur = crm_conn.cursor()
    # date_from 기준 6개월 전부터, date_to 까지의 수술 이력
    cur.execute(SURGERY_SQL, (date_from, date_to))
    out = {}
    for r in cur.fetchall():
        pno = (r.patient_no or "").strip()
        od = (r.op_date or "").strip()
        jinryo = str(r.jinryo or "").strip()
        if not pno or not od:
            continue
        try:
            opd = datetime.strptime(od, "%Y-%m-%d")
        except ValueError:
            continue
        months = 3 if jinryo == "3" else 6      # 재수술 3개월, 그외 6개월
        free_until = _add_months(opd, months)
        out.setdefault(pno, []).append((opd, free_until, jinryo == "3"))
    return out


# 검사기록 없이 단독 수납해도 정상인 코드 (장비 없이 하는 검사)
NO_EXAM_OK_CODES = {"E9006"}

# OCT 무료코드 (프리코드 목록 제외·OCT 판정 공용)
OCT_FREE_CODES = {"FREE82", "FREE96", "FREE98"}

# 프리코드 목록에서 추가로 뺄 코드 (사용 부서가 '원래 FREE'라고 알려준 코드를 여기에 추가)
#  2026-10-26 현업 담당자: EMR 기본세팅에 들어있는 FREE 코드 = 정상, 할인사유 입력 불필요
#  2026-10-27 기준 확정: 프리코드 탭 제외는 '기본세팅 FREE'만. 기본세팅이 바뀌면 이 목록만 고치면 됨
FREE_LIST_EXCLUDE_EXTRA = {"FREE84", "FREE93", "FREE95", "FREE97", "FREE99"}


def _is_surgery_free(pno, visit_date, surgery_free):
    """해당 환자·검사일이 수술 프리 기간에 드는지."""
    if not surgery_free:
        return False
    from datetime import datetime
    recs = surgery_free.get(pno)
    if not recs:
        return False
    try:
        vd = datetime.strptime(visit_date, "%Y-%m-%d")
    except ValueError:
        return False
    for opd, free_until, _ in recs:
        if opd <= vd <= free_until:
            return True
    return False


# =====================================================================
# [3] 수납 데이터 로드 (EMR billing_items)  ← 연동부(골격)
# =====================================================================
# billing_items 조회 SQL (visit_date 기간). 취소·제외 건은 애초에 이력이 안 남으므로
# 별도 필터 불필요. order_code = 청구코드(동일). pay_type 1=비급여, 2=Free(무료), 3=보험100%.
BILLING_ITEMS_SQL = sql_q("""
SELECT
    LTRIM(RTRIM(<<billing_items.patient_no>>))        AS patient_no,   -- 차트번호(공백제거)
    CONVERT(char(10), <<billing_items.visit_date>>, 23) AS visit_date,   -- YYYY-MM-DD
    LTRIM(RTRIM(<<billing_items.order_code>>))         AS billing_code,  -- = 청구코드
    <<billing_items.pay_type>>                        AS type_no       -- 2 = 무료(Free), 1=비급여, 3=보험100%
FROM <<billing_items>>
WHERE <<billing_items.visit_date>> >= ? AND <<billing_items.visit_date>> < DATEADD(day, 1, ?)
""")

def fetch_billing_items(date_from, date_to, conn):
    """EMR billing_items 조회(기간) → 수납 레코드 리스트 반환."""
    cur = conn.cursor()
    cur.execute(BILLING_ITEMS_SQL, (date_from, date_to))
    return [{"patient_no": r.patient_no,
             "visit_date": r.visit_date,
             "billing_code": r.billing_code,
             "type_no": r.type_no} for r in cur.fetchall()]


# 검사 CRM 진행 건(visit_type='M') 조회 → 해당 환자의 그날 건은 대사 제외
# visit_ymd 는 char(8) 형식('20260102') 이므로 하이픈 없는 문자열로 비교한다.
VISITS_SQL = sql_q("""
SELECT DISTINCT
    LTRIM(RTRIM(<<visits.patient_no>>)) AS patient_no,
    LTRIM(RTRIM(<<visits.visit_ymd>>)) AS md_dt
FROM <<visits>>
WHERE <<visits.visit_type>> = 'M'
  AND LTRIM(RTRIM(<<visits.visit_ymd>>)) >= ? AND LTRIM(RTRIM(<<visits.visit_ymd>>)) <= ?
""")

def fetch_crm_exclusions(date_from, date_to, conn):
    """
    검사 CRM 진행 환자(환자번호, 날짜) 집합 반환(기간) → 대사에서 제외.
    visit_ymd 는 char(8) 'YYYYMMDD' (사전순=날짜순) 이므로 문자열 범위비교.
    """
    ymd_from = date_from.replace("-", "")
    ymd_to = date_to.replace("-", "")
    cur = conn.cursor()
    cur.execute(VISITS_SQL, (ymd_from, ymd_to))
    out = set()
    for r in cur.fetchall():
        pno = (r.patient_no or "").strip()
        d = (r.md_dt or "").strip()
        if len(d) == 8 and d.isdigit():
            d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        out.add((pno, d))
    return out


# EMR 차트(닥터소견·환자증상) 존재 여부 — chart_images, category_id='50'
# in_date 는 char(8) 'YYYYMMDD'.
CHART_IMAGES_SQL = sql_q("""
SELECT DISTINCT
    LTRIM(RTRIM(<<chart_images.patient_no>>)) AS patient_no,
    LTRIM(RTRIM(<<chart_images.in_date>>))   AS in_date
FROM <<chart_images>>
WHERE <<chart_images.category_id>> = '50'
  AND LTRIM(RTRIM(<<chart_images.in_date>>)) >= ? AND LTRIM(RTRIM(<<chart_images.in_date>>)) <= ?
""")

def fetch_emr_charts(date_from, date_to, conn):
    """
    EMR 차트(category_id=50) 존재하는 (환자번호, 날짜) 집합 반환(기간).
    in_date char(8) → YYYY-MM-DD 로 변환.
    """
    ymd_from = date_from.replace("-", "")
    ymd_to = date_to.replace("-", "")
    cur = conn.cursor()
    cur.execute(CHART_IMAGES_SQL, (ymd_from, ymd_to))
    out = set()
    for r in cur.fetchall():
        pno = (r.patient_no or "").strip()
        d = (r.in_date or "").strip()
        if len(d) == 8 and d.isdigit():
            d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        out.add((pno, d))
    return out


# 초재진 오류 검출 — visits.first_visit_flag (F=초진, R/C/G=재진, D=산정안함)
#  2026-10-26 현업 담당자 피드백 반영
#   · 일반/보험 구분 = visits.insurance_kind ('00'=일반, 그 외(11 등)=보험)
#   · 보험 초진↔보험 재진, 일반 초진↔일반 재진끼리만 비교 (서로 섞지 않음)
#   · 산정안함(D)은 일반·보험 모두 제외 — 판정 대상에서도, '직전 방문' 기준에서도 뺀다
#   · 판정: 같은 구분의 직전 방문(산정안함 제외) + 달력 3개월 이후(+1일부터)=초진, 이내=재진
#     예) 01-01 방문 → 04-01 까지 재진, 04-02 부터 초진
CHOJAE_VALID = ("F", "R", "C", "G")

# ---- 판정 옵션 (2026-10-27 준비 → 같은 날 현업 담당자 회신으로 확정) ----
# 5-1) 초재진: 검사CRM(수술 상담 검사, 접수구분 visit_type='M') 방문을 '직전 방문' 기준에서 뺄지
#      ('재진이어야 함' 건의 직전 보험 방문이 검사CRM인 경우가 많았음)
#      ▶ 10/27 확정: 끔(False). 수술 여부와 무관하게 보험→보험 짝꿍 —
#        검사CRM 보험 초진 후 3개월 안 보험 진료는 보험 재진이 맞음(초진 입력은 실수)
CHOJAE_SKIP_EXAM_CRM = False
#   └ 위 옵션의 범위: "항상" = 검사CRM 방문은 언제나 제외
#                    "수술시" = 검사CRM 이후 오늘 사이에 수술 접수(visit_type='O')가 있을 때만 제외
#     (시뮬레이션: 검사CRM 후 초진 입력은 사이에 수술이 있는 경우가 많고, 재진 입력은 대부분 수술 없음)
CHOJAE_SKIP_EXAM_CRM_MODE = "항상"
# 5-2) 건조증: 수술 후 프리 기간(시력교정 6개월·재수술 3개월) 고객은 보험 접수여도 상병 체크 제외할지
#      ▶ 10/27 확정: 켬(True). 수술 후 고객은 보험 진료여도 H1618·H0411 불필요
DRYEYE_SKIP_SURGERY_FREE = True

# ---- 2026-10-30(금) 현업 담당자 회신 대비 스위치 (10/28 준비, 기본값 = 현재 동작) ----
# 1) Pentacam FREE84(무료) + EZ901 도 '약물치료확인'으로 띄울지 (False면 FREE84 받은 날은 제외)
#      ▶ 10/30 확정: FREE84+EZ901 = Pentacam+Topo 같이 검사한 정상 수납 → 띄우지 않음
DRUG_INCLUDE_FREE84 = False
# 3) 초재진 보험유형 묶음: "묶음" = 00 일반 / 그 외(11·21·31) 전부 보험
#                         "유형별" = 11·21·31 을 각각 따로 짝꿍 (예: 의료급여↔의료급여)
INS_GROUP_MODE = "묶음"   # ▶ 11/02 확정: 의료급여 1종(21)·2종(31)도 보험과 같은 짝꿍
# 4) 9월 데이터로 완화한 규칙 (False 로 바꾸면 미팅 때 원래 규칙으로 되돌림)
OCT_ANY_CODE_OK = True       # OCT: K9007·EZ902·E9003 중 하나라도 있으면 정상 (False: K9007+EZ902 / Optomap 동시 E9003+EZ902 둘 다 필수)
K5M_E9006_ONLY = True        # K5M: E9006 있으면 정상 (False: 개수별 E9006/-1/E9001 + 초과청구 판정)
SLITLAMP_OPTIONAL = False    # ▶ 10/30 확정 False: Slitlamp 기본 E9001 수납 필수 (True: 수납 안 해도 정상)
ALSCAN_DREAMLENS_OK = False  # ▶ 10/30 False (AL-SCAN 은 아래 ALSCAN_RULE_1030 으로 판정)

# ---- 2026-10-30 현업 담당자 회신 — 장비별 기본세팅 규칙 (True = 새 규칙 사용) ----
# OCT : 기본 K9007+EZ902. K9007 없으면 '옵토맵확인', E9002(녹내장 상병 없음)이면 '망막급여확인', EZ902 없으면 수납누락
#       11/02: 드림렌즈 고객 K9007 단독 = 정상, Cirrus 단일 검사 EZ902 단독 = 정상
OCT_RULE_1030 = True
# K5M : 11/02 확정 — 검사 수(검사기록 시스템 K5M 기록 수)만큼 수납(BUT=E9006 필수, E9006-1, MEIBO=E9001).
#       E9001 있으면 'MEIBO확인'(그날 Slitlamp 검사 없을 때)
K5M_RULE_1030 = True
# AL-SCAN : 기본 FREE97(무료). K9006 받으면 '드림렌즈신규확인'
ALSCAN_RULE_1030 = True
# 10/30 결과 검토 후 보정(현업 담당자 확인 요청 중) — 근거가 이미 있으면 확인 목록에서 제외
#  · 옵토맵: K9007 없어도 그날 검사기록 시스템에 Optomap 검사 기록이 있으면 정상(E9003+EZ902 = OCT+Optomap 조건표)
#      대부분 그날 Optomap 검사가 있음 → 남는 건 Cirrus+시야 등 소수
OPTOMAP_EXAM_OK = True
#  · 녹내장: E9002 이 있어도 그날 녹내장 상병(H40·H42)이 있으면 정상
#      대부분 녹내장 상병이 있음
GLAUCOMA_DX_OK = True
GLAUCOMA_DX_PREFIX = ("H40", "H42")
# Slitlamp : 기본 E9001 → 수납 필수 (위 SLITLAMP_OPTIONAL = False)


def _ins_group(kind):
    """insurance_kind → '일반' / '보험' (INS_GROUP_MODE='유형별' 이면 '보험11'·'보험21' 처럼 유형별)."""
    k = (kind or "").strip()
    if k == "00":
        return "일반"
    return f"보험{k}" if INS_GROUP_MODE == "유형별" and k != "11" else "보험"


def fetch_chojae_alerts(date_from, date_to, conn):
    """
    초재진 구분이 잘못 입력된 (환자,날짜) 알림 반환.
    반환: [(환자,날짜,'초재진오류','보험 초진이어야 함(재진 입력됨)' 등)]
    """
    from datetime import datetime
    def _add_months(d, m):
        import calendar
        y = d.year + (d.month - 1 + m) // 12
        mo = (d.month - 1 + m) % 12 + 1
        day = min(d.day, calendar.monthrange(y, mo)[1])
        return datetime(y, mo, day)

    cur = conn.cursor()
    ymd_from = date_from.replace("-", "")
    ymd_to = date_to.replace("-", "")
    # 1) 기간 내 접수 (환자, 날짜, 초재진코드, 보험유형)
    cur.execute(sql_q("""
        SELECT LTRIM(RTRIM(<<visits.patient_no>>)) AS pno,
               LTRIM(RTRIM(<<visits.visit_ymd>>)) AS d,
               LTRIM(RTRIM(<<visits.first_visit_flag>>)) AS fdrc,
               LTRIM(RTRIM(<<visits.insurance_kind>>)) AS kind
        FROM <<visits>>
        WHERE LTRIM(RTRIM(<<visits.visit_ymd>>)) >= ? AND LTRIM(RTRIM(<<visits.visit_ymd>>)) <= ?
    """), (ymd_from, ymd_to))
    targets = []
    pnos = set()
    for r in cur.fetchall():
        pno = (r.pno or "").strip(); d = (r.d or "").strip()
        fdrc = (r.fdrc or "").strip().upper(); kind = (r.kind or "").strip()
        if len(d) == 8 and d.isdigit():
            targets.append((pno, d, fdrc, kind)); pnos.add(pno)
    if not targets:
        return []
    # 2) 대상 환자들의 과거 방문 (산정안함 제외, 구분별)
    visits = {}   # (pno, 구분) -> {날짜: 접수구분}
    surgeries = {}  # pno -> set(수술 접수 날짜)  (검사CRM '수술시' 옵션용)
    CHUNK = 500
    pno_list = list(pnos)
    for i in range(0, len(pno_list), CHUNK):
        chunk = pno_list[i:i+CHUNK]
        ph = ",".join("?" * len(chunk))
        cur.execute(sql_q(f"""
            SELECT LTRIM(RTRIM(<<visits.patient_no>>)) AS pno, LTRIM(RTRIM(<<visits.visit_ymd>>)) AS d,
                   LTRIM(RTRIM(<<visits.first_visit_flag>>)) AS fdrc, LTRIM(RTRIM(<<visits.insurance_kind>>)) AS kind,
                   LTRIM(RTRIM(ISNULL(<<visits.visit_type>>, ''))) AS tp
            FROM <<visits>>
            WHERE LTRIM(RTRIM(<<visits.patient_no>>)) IN ({ph})
              AND LTRIM(RTRIM(<<visits.visit_ymd>>)) <= ?
        """), (*chunk, ymd_to))
        for r in cur.fetchall():
            p = (r.pno or "").strip(); d = (r.d or "").strip()
            fdrc = (r.fdrc or "").strip().upper()
            tp = (getattr(r, "tp", "") or "").strip().upper()
            if not (len(d) == 8 and d.isdigit()):
                continue
            if tp == "O":
                surgeries.setdefault(p, set()).add(d)
            if fdrc not in CHOJAE_VALID:        # 산정안함(D)·공백은 기준에서 제외
                continue
            visits.setdefault((p, _ins_group(r.kind)), {})[d] = tp
    # 3) 판정
    alerts = []
    for pno, d, fdrc, kind in targets:
        if fdrc not in CHOJAE_VALID:            # 산정안함(D)·공백 제외
            continue
        grp_name = _ins_group(kind)
        vmap = visits.get((pno, grp_name), {})
        vs = []
        for x in sorted(x for x in vmap if x < d):
            if CHOJAE_SKIP_EXAM_CRM and vmap[x] == "M":   # 검사CRM 방문 제외(옵션)
                if CHOJAE_SKIP_EXAM_CRM_MODE != "수술시" or \
                        any(x < sd < d for sd in surgeries.get(pno, ())):
                    continue
            vs.append(x)
        cur_dt = datetime.strptime(d, "%Y%m%d")
        if not vs:
            should = "F"   # 같은 구분 이전 방문 없음 → 초진이어야
        else:
            prev = datetime.strptime(vs[-1], "%Y%m%d")
            should = "F" if cur_dt > _add_months(prev, 3) else "R"
        actual = "F" if fdrc == "F" else "R"    # R/C/G = 재진
        if should != actual:
            date_disp = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            if should == "F":
                msg = f"{grp_name} 초진이어야 함(재진 입력됨)"
            else:
                prev_disp = f"{vs[-1][:4]}-{vs[-1][4:6]}-{vs[-1][6:]}"
                msg = f"{grp_name} 재진이어야 함(초진 입력됨, 직전 {prev_disp})"
            alerts.append((pno, date_disp, "초재진오류", msg))
    return alerts


# 주상병 오류 검출용 — diagnoses 에서 그날 주상병(dx_seq=0)이 H3588/H4019 인 건
#  visit_date 는 datetime 가정.
BAD_MAIN_DX = ("H3588", "H4019")
DIAGNOSES_MAIN_SQL = sql_q("""
SELECT
    LTRIM(RTRIM(<<diagnoses.patient_no>>))            AS patient_no,
    CONVERT(char(10), <<diagnoses.visit_date>>, 23)     AS visit_date,
    LTRIM(RTRIM(<<diagnoses.dx_code>>))             AS dx_code
FROM <<diagnoses>>
WHERE <<diagnoses.visit_date>> >= ? AND <<diagnoses.visit_date>> < DATEADD(day, 1, ?)
  AND <<diagnoses.dx_seq>> = 0
""")

GLAUCOMA_DX_SQL = sql_q("""
SELECT DISTINCT
    LTRIM(RTRIM(<<diagnoses.patient_no>>))            AS patient_no,
    CONVERT(char(10), <<diagnoses.visit_date>>, 23)     AS visit_date,
    UPPER(LTRIM(RTRIM(<<diagnoses.dx_code>>)))      AS dx_code
FROM <<diagnoses>>
WHERE <<diagnoses.visit_date>> >= ? AND <<diagnoses.visit_date>> < DATEADD(day, 1, ?)
""")

GAT_NOTE_TABLES = (sql_q("<<doctor_notes>>"), sql_q("<<doctor_notes_extra>>"))   # 닥터소견(TX). 일부 날짜는 doctor_notes_extra 에만 있음

def fetch_gat_charted(date_from, date_to, conn):
    """그날 닥터소견에 'GAT'가 적힌 (환자, 날짜) 집합. 테이블을 못 읽으면 그 테이블은 건너뜀."""
    out = set()
    cur = conn.cursor()
    for tbl in GAT_NOTE_TABLES:
        try:
            cur.execute(sql_q(f"""
                SELECT LTRIM(RTRIM(<<doctor_notes.patient_no>>)) AS p,
                       CONVERT(varchar(10), TRY_CAST(<<doctor_notes.visit_date>> AS datetime), 23) AS d,
                       CAST(<<doctor_notes.note_text>> AS NVARCHAR(MAX)) AS txt
                FROM {tbl}
                WHERE LTRIM(RTRIM(<<doctor_notes.note_group>>)) = 'TX' AND <<doctor_notes.note_text>> LIKE '%GAT%'
                  AND TRY_CAST(<<doctor_notes.visit_date>> AS datetime) >= ?
                  AND TRY_CAST(<<doctor_notes.visit_date>> AS datetime) < DATEADD(day, 1, ?)"""),
                (date_from, date_to))
            for r in cur.fetchall():
                if r.p and r.d and GAT_NOTE_RE.search(r.txt or ""):
                    out.add((r.p, r.d))
        except Exception:
            continue
    return out


def find_gat_unbilled(gat_charted, billing_items_rows):
    """닥터소견에 GAT가 있는데 K9004 수납이 없는 (환자, 날짜) → GAT수납확인 리스트.
    billing_items_rows 는 대사 대상(CRM 외래·드림렌즈)으로 걸러진 것 — 처방이 하나도 없는 날은 제외."""
    billed = defaultdict(set)
    for r in billing_items_rows:
        billed[((r["patient_no"] or "").strip(), (r["visit_date"] or "").strip())].add(
            (r["billing_code"] or "").strip().upper())
    out = []
    for k in sorted(gat_charted or (), key=lambda x: (x[1], x[0])):
        got = billed.get(k)
        if got and not any(c in got for c in GAT_BILL_CODES):
            out.append((k[0], k[1], "GAT(K9004)", "닥터소견에 GAT 있음 — K9004 수납 없음"))
    return out


def fetch_glaucoma_dx(date_from, date_to, conn):
    """그날 상병에 녹내장(H40·H42)이 있는 (환자, 날짜) 집합."""
    cur = conn.cursor()
    cur.execute(GLAUCOMA_DX_SQL, (date_from, date_to))
    return {((r.patient_no or "").strip(), (r.visit_date or "").strip())
            for r in cur.fetchall()
            if (r.dx_code or "").startswith(GLAUCOMA_DX_PREFIX)}


def fetch_bad_main_dx(date_from, date_to, conn):
    """주상병(dx_seq=0)이 H3588/H4019 인 (환자,날짜,상병) 리스트 반환."""
    cur = conn.cursor()
    cur.execute(DIAGNOSES_MAIN_SQL, (date_from, date_to))
    out = []
    for r in cur.fetchall():
        code = (r.dx_code or "").strip().upper()
        if code in BAD_MAIN_DX:
            out.append(((r.patient_no or "").strip(),
                        (r.visit_date or "").strip(), code))
    return out


# 건조증 인공눈물 약 목록 — order_sets 의 group_code='31' 중 '숫자로만' 된 코드(=약)
DRYEYE_ORDER_SETS_SQL = sql_q("""
SELECT DISTINCT LTRIM(RTRIM(<<order_sets.item_code>>)) AS code
FROM <<order_sets>> WHERE <<order_sets.group_code>> = '31'
""")

def fetch_dryeye_drugs(conn):
    """건조증 약 코드 집합 반환(숫자 6자리+ 만 = 약)."""
    cur = conn.cursor()
    cur.execute(DRYEYE_ORDER_SETS_SQL)
    out = set()
    for r in cur.fetchall():
        code = (r.code or "").strip()
        if code.isdigit() and len(code) >= 6:
            out.add(code)
    return out


DRYEYE_REQUIRED_DX = ("H1618", "H0411")
# 2026-11-09 현업 담당자 9월 목록 확인 결과 반영
#  · 인공눈물을 비급여(유형1)·Free(유형2)로 처방하면 상병 불필요 → 보험 처방일 때만 체크
DRYEYE_SKIP_NONBENEFIT = True
DRYEYE_NONBENEFIT_TYPES = ("1", "2")
#  · H101(아토피결막염)이 있으면 H1618(표재성 각막염)은 중복으로 넣지 않음 → H1618 대신 인정
DRYEYE_H101_OK = True

# ---- 2026-11-09 현업 담당자 미매핑 코드 확인 결과 ----
# 기본검사: 보험 진료(산정안함 제외)는 K9002(세극등)·K9001(ARK)·K9003(IOP) 세 가지가 기본.
#           하나라도 없으면 '기본검사확인'. 일반 접수·산정안함은 보지 않음. CRM 외래·드림렌즈만
#  ▶ 11/11 결과 건수가 많아 잠시 끔. 현업 담당자 회신: 드림렌즈 정기검진은 안압 제외, 그 외는 안압 항상 잼
#    → 드림렌즈 예외 반영. 외래 K9003 누락 목록을 현업 담당자이 확인한 뒤 켤 것
BASIC_EXAM_CHECK = True    # 11/16 현업 담당자 확인 완료(표시 방식 확정) → 켬
BASIC_EXAM_DREAMLENS_SKIP_IOP = True   # 드림렌즈 접수(visit_type='D')는 K9003(안압) 없어도 됨
BASIC_EXAM_CODES = ("K9002", "K9001", "K9003")
#  ▶ 11/16 현업 담당자 1차 확인 결과 반영
#    · 녹내장 고객은 K9003 대신 K9004(GAT)로 수납 → 기본검사 누락이 아니라 'GAT차팅확인'으로 표시
#    · 검사CRM 접수(visit_type='M')는 CRM으로 검사비를 받으므로 기본검사 체크 제외
#    · IPL 치료·알러지·의사 세극등 생략·전날 검사·렌즈만 확인은 자동 판별 불가 → 기본검사확인으로 그대로 표시
BASIC_EXAM_GAT_CODES = ("K9004", "E9005")   # 12/04: E9005(안압 정밀측정 청구코드) 직접 수납도 GAT (현업 담당자 확인)
BASIC_EXAM_SKIP_EXAM_CRM = True
#  ▶ 11/16 현업 담당자 요청: MZ901 계열(MZ901, MZ901-OL, MZ901-OL1~OL6) 처방이 있는 날은 K9002(세극등)만 있으면 정상
#    (MZ901-OL7 처럼 번호가 늘어나도 자동 포함)
BASIC_EXAM_SLIT_ONLY_RE = re.compile(r"^MZ901(-OL\d*)?$")
#  ▶ 11/16 현업 담당자 2차 확인 결과 반영
#    · Free 고객은 기본검사를 FREE 코드로 받음 → 해당 검사 수납으로 인정 (FREE900 세극등 · FREE92 ARK · FREE90 IOP)
#    · 세극등을 K9002 대신 EY901·K9005 로 받으면 → 기본검사 누락이 아니라 'BUT차팅확인'
#    · 예약 취소(내원 안 함)·진료만·알러지·다래끼·통증·출혈·전날 검사·렌즈만 확인은 자동 판별 불가 → 기본검사확인
BASIC_EXAM_FREE_EQUIV = {"K9002": ("FREE900",), "K9001": ("FREE92",), "K9003": ("FREE90",)}
BASIC_EXAM_BUT_CODES = ("EY901", "K9005")
#  ▶ 12/04 현업 담당자: '의사 GAT 차팅 있는 건 제외' — 그날 닥터소견(doctor_notes·doctor_notes_extra 그룹 TX)에
#    'GAT'가 적혀 있으면 GAT차팅확인에서 뺀다.
GAT_SKIP_IF_CHARTED = True
#  ▶ 12/04 현업 담당자 요청: 반대 방향 — 닥터소견에 GAT가 있는데 그날 K9004 수납이 없으면 'GAT수납확인'
#    (그날 처방이 하나도 없는 날은 제외)
GAT_UNBILLED_CHECK = True
#    12/04 현업 담당자 확인: Free 고객은 FREE90으로 받는 게 정상, E9005 직접 수납도 정상 → GAT 수납으로 인정
GAT_BILL_CODES = ("K9004", "E9005", "FREE90")
GAT_NOTE_RE = re.compile(r"(?<![A-Za-z])GAT(?![A-Za-z])")
#  ▶ 11/16 예약 취소(내원 안 함): EMR 접수는 남지만 그날 처방이 하나도 없음 → 기본검사 체크 제외
#    (다른 판정은 검사·수납 기록끼리 비교라 원래 안 걸렸고, 기본검사만 '접수 기준'이라 걸렸음)
BASIC_EXAM_SKIP_NO_ORDER = True
# OQAS(HD Analyzer): 기본세팅 FREE93. E9008 으로 받으면 '오카스수납확인'
OQAS_RULE_1109 = True


def fetch_basic_exam_alerts(date_from, date_to, conn, billing_items_rows, include_set=None, gat_out=None,
                            but_out=None, gat_charted=None):
    """보험 진료(일반·산정안함 제외) 중 기본검사 3종이 빠진 (환자,날짜) → 기본검사확인.
    K9003 대신 K9004(GAT)로 받은 건은 gat_out 리스트에 'GAT차팅확인'으로 넣는다 (11/16)."""
    cur = conn.cursor()
    cur.execute(sql_q("""
        SELECT LTRIM(RTRIM(<<visits.patient_no>>)) AS pno, LTRIM(RTRIM(<<visits.visit_ymd>>)) AS d,
               LTRIM(RTRIM(<<visits.insurance_kind>>)) AS kind, LTRIM(RTRIM(<<visits.first_visit_flag>>)) AS fdrc,
               LTRIM(RTRIM(ISNULL(<<visits.visit_type>>, ''))) AS tp
        FROM <<visits>>
        WHERE LTRIM(RTRIM(<<visits.visit_ymd>>)) >= ? AND LTRIM(RTRIM(<<visits.visit_ymd>>)) <= ?
    """), (date_from.replace("-", ""), date_to.replace("-", "")))
    targets = set()
    dreamlens_days = set()
    for r in cur.fetchall():
        d = (r.d or "").strip()
        if len(d) != 8 or not d.isdigit():
            continue
        if _ins_group(r.kind) == "일반" or (r.fdrc or "").strip().upper() not in CHOJAE_VALID:
            continue                      # 일반 접수·산정안함은 무시
        key = ((r.pno or "").strip(), f"{d[:4]}-{d[4:6]}-{d[6:]}")
        if BASIC_EXAM_SKIP_EXAM_CRM and (getattr(r, "tp", "") or "").strip().upper() == "M":
            continue                      # 11/16 검사CRM 접수 제외
        if include_set is None or key in include_set:
            targets.add(key)
            if (getattr(r, "tp", "") or "").strip().upper() == "D":
                dreamlens_days.add(key)
    billed = {}
    for r in billing_items_rows:
        k = ((r.get("patient_no") or "").strip(), (r.get("visit_date") or "").strip())
        billed.setdefault(k, set()).add((r.get("billing_code") or "").strip().upper())
    alerts = []
    for (p, d) in sorted(targets):
        got = billed.get((p, d), set())
        if BASIC_EXAM_SKIP_NO_ORDER and not got:
            continue                      # 11/16 처방 0건 = 예약 취소·미내원
        if any(BASIC_EXAM_SLIT_ONLY_RE.match(x) for x in got):
            need = ["K9002"]              # 11/16 MZ901 계열은 세극등만
        else:
            need = [c for c in BASIC_EXAM_CODES
                    if not (c == "K9003" and BASIC_EXAM_DREAMLENS_SKIP_IOP and (p, d) in dreamlens_days)]
        lack = [c for c in need if c not in got
                and not any(f in got for f in BASIC_EXAM_FREE_EQUIV.get(c, ()))]   # 11/16 FREE 코드 인정
        but = [b for b in BASIC_EXAM_BUT_CODES if b in got]
        if "K9002" in lack and but:
            lack.remove("K9002")          # 11/16 세극등을 EY901·K9005 로 수납 → BUT차팅확인
            if but_out is not None:
                but_out.append((p, d, f"BUT({but[0]})", f"K9002 대신 {but[0]} — BUT 차팅 확인"))
        if "K9003" in lack and any(g in got for g in BASIC_EXAM_GAT_CODES):
            lack.remove("K9003")          # 11/16 녹내장 GAT(K9004) 수납 → 누락 아님
            if gat_out is not None and not (gat_charted and (p, d) in gat_charted):
                gat_out.append((p, d, "GAT(K9004)", "K9003 대신 K9004 — GAT 차팅 확인"))
        if lack:
            alerts.append((p, d, "기본검사", "누락: " + ", ".join(lack)))
    return alerts

# 일반(비보험) 접수 판별 — 2026-10-26 현업 담당자 피드백
#  수술 전 고객·수술 후 6개월 고객이 '일반[외래]'로 오면 상병 필수가 아니므로
#  건조증 상병 체크에서 제외한다.
#  ※ 일반/보험이 visits 어느 컬럼에 있는지 확인 후 아래 SQL 을 채운다.
#    (check_ilban_bohum.py 결과로 결정) — None 이면 제외 없이 기존대로 동작
#  일반 = visits.insurance_kind '00'
#  그날 접수가 '전부' 일반일 때만 제외 (보험 접수가 하나라도 있으면 상병 체크 유지)
ILBAN_SQL = sql_q("""
SELECT LTRIM(RTRIM(<<visits.patient_no>>)) AS pno, LTRIM(RTRIM(<<visits.visit_ymd>>)) AS d,
       LTRIM(RTRIM(<<visits.insurance_kind>>)) AS kind
FROM <<visits>>
WHERE LTRIM(RTRIM(<<visits.visit_ymd>>)) >= ? AND LTRIM(RTRIM(<<visits.visit_ymd>>)) <= ?
""")

def fetch_ilban_visits(date_from, date_to, conn):
    """그날 접수가 모두 일반(insurance_kind='00')인 (환자, 'YYYY-MM-DD') 집합."""
    if not ILBAN_SQL:
        return set()
    cur = conn.cursor()
    cur.execute(ILBAN_SQL, (date_from.replace("-", ""), date_to.replace("-", "")))
    kinds = {}
    for r in cur.fetchall():
        d = (r.d or "").strip()
        if len(d) == 8 and d.isdigit():
            key = ((r.pno or "").strip(), f"{d[:4]}-{d[4:6]}-{d[6:]}")
            kinds.setdefault(key, set()).add(_ins_group(r.kind))
    return {k for k, g in kinds.items() if g == {"일반"}}

def fetch_dryeye_dx_alerts(date_from, date_to, conn, dryeye_drugs):
    """
    건조증 인공눈물 약 처방된 (환자,날짜) 중 상병에 H1618·H0411 둘 다
    없는 건을 알림으로 반환. [(환자,날짜,'건조증처방','상병누락: H0411')]
    """
    if not dryeye_drugs:
        return []
    cur = conn.cursor()
    cur.execute(sql_q("""
        SELECT DISTINCT LTRIM(RTRIM(<<billing_items.patient_no>>)) AS pno,
               CONVERT(char(10), <<billing_items.visit_date>>, 23) AS d,
               LTRIM(RTRIM(<<billing_items.order_code>>)) AS code,
               LTRIM(RTRIM(CAST(<<billing_items.pay_type>> AS varchar(5)))) AS t
        FROM <<billing_items>>
        WHERE <<billing_items.visit_date>> >= ? AND <<billing_items.visit_date>> < DATEADD(day, 1, ?)
    """), (date_from, date_to))
    presc = set()
    for r in cur.fetchall():
        if (r.code or "").strip() not in dryeye_drugs:
            continue
        t = (getattr(r, "t", "") or "").strip()
        if DRYEYE_SKIP_NONBENEFIT and t in DRYEYE_NONBENEFIT_TYPES:
            continue      # 비급여·Free 처방은 상병 불필요 (11/09 확정)
        presc.add((r.pno.strip(), r.d.strip()))
    if not presc:
        return []
    cur.execute(sql_q("""
        SELECT LTRIM(RTRIM(<<diagnoses.patient_no>>)) AS pno,
               CONVERT(char(10), <<diagnoses.visit_date>>, 23) AS d,
               LTRIM(RTRIM(<<diagnoses.dx_code>>)) AS dx
        FROM <<diagnoses>>
        WHERE <<diagnoses.visit_date>> >= ? AND <<diagnoses.visit_date>> < DATEADD(day, 1, ?)
    """), (date_from, date_to))
    dx_by_visit = {}
    for r in cur.fetchall():
        dx_by_visit.setdefault((r.pno.strip(), r.d.strip()), set()).add((r.dx or "").strip().upper())
    alerts = []
    for (pno, d) in sorted(presc):
        dz = dx_by_visit.get((pno, d), set())
        miss = [x for x in DRYEYE_REQUIRED_DX if x not in dz]
        if DRYEYE_H101_OK and "H1618" in miss and "H101" in dz:
            miss.remove("H1618")   # H101 있으면 H1618 중복 입력 안 함 (11/09 확정)
        if miss:
            alerts.append((pno, d, "건조증처방", "상병누락: " + ", ".join(miss)))
    return alerts


# =====================================================================
# 프리코드 목록 (5번) — 무료/비급여 항목을 환자·날짜별로
#   프리코드 = billing_items FREE~ 또는 pay_type=2
#   구분: 수술프리 기간(수술 6개월/재수술 3개월)이면 '비급여', 아니면 '무료'
#   할인사유 = payments.discount_reason, 수술날짜 = surgery_free
# =====================================================================
PAYMENTS_SQL = sql_q("""
SELECT LTRIM(RTRIM(<<payments.patient_no>>)) AS pno,
       CONVERT(char(10), <<payments.pay_date>>, 23) AS d,
       LTRIM(RTRIM(<<payments.discount_reason>>)) AS reason
FROM <<payments>>
WHERE <<payments.pay_date>> >= ? AND <<payments.pay_date>> < DATEADD(day, 1, ?)
  AND LTRIM(RTRIM(<<payments.discount_reason>>)) <> ''
""")

def build_free_list(date_from, date_to, billing_items_rows, surgery_free, conn,
                    include_set=None, free_codes=None, exclude_codes=None,
                    device_to_codes=None):
    """
    프리코드 목록 반환.
    [(차트번호, 구분, 진료날짜, 수술날짜, 할인사유, [코드들])]
      구분: '비급여'(수술프리기간) / '무료'
    프리 판정 = 매핑표 무료코드 / pay_type=2 / 코드가 FREE로 시작 (reconcile 과 동일)
    """
    from datetime import datetime
    free_codes = free_codes or set()
    exclude_codes = exclude_codes or {}
    # 프리코드 목록 제외 기준 = EMR 기본세팅의 FREE 코드만 (2026-10-27 현업 담당자 기준 확정)
    #  · 제외: FREE_LIST_EXCLUDE_EXTRA (기본세팅 FREE 5개)
    #  · 남김: 그 외 FREE~ 코드(FREE94·FREE83·OCT FREE82/FREE96/FREE98 등 매핑표 무료코드 포함),
    #          기본세팅 일반코드(K9007 등)를 유형2(Free)로 받은 경우
    default_free = set(FREE_LIST_EXCLUDE_EXTRA)
    # 1) 할인사유 (환자,날짜) -> 사유
    reason_map = {}
    try:
        cur = conn.cursor()
        cur.execute(PAYMENTS_SQL, (date_from, date_to))
        for r in cur.fetchall():
            reason_map[((r.pno or "").strip(), (r.d or "").strip())] = (r.reason or "").strip()
    except Exception:
        pass

    # 2) billing_items 에서 프리코드 수집 (매핑표무료 / 유형2 / FREE접두어)
    grp = {}   # (pno,date) -> set(codes)
    for r in billing_items_rows:
        pno = (r.get("patient_no") or "").strip()
        date = (r.get("visit_date") or "").strip()
        code = (r.get("billing_code") or "").strip().upper()
        type_no = str(r.get("type_no") or "").strip()
        if include_set is not None and (pno, date) not in include_set:
            continue
        if code in exclude_codes:
            continue
        if code in default_free:          # 기본세팅 FREE → 목록 제외
            continue
        if code in free_codes or type_no == "2" or code.startswith("FREE"):
            grp.setdefault((pno, date), set()).add(code)

    # 3) 수술프리 판정 → 구분·수술날짜
    def _surg_info(pno, date):
        recs = (surgery_free or {}).get(pno)
        if not recs:
            return None
        try:
            vd = datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            return None
        for opd, free_until, is_re in recs:
            if opd <= vd <= free_until:
                return opd.strftime("%Y-%m-%d")
        return None

    rows = []
    for (pno, date), codes in grp.items():
        surg_date = _surg_info(pno, date)
        gubun = "비급여" if surg_date else "무료"
        reason = reason_map.get((pno, date), "")
        rows.append((pno, gubun, date, surg_date or "", reason, sorted(codes)))
    rows.sort(key=lambda r: (r[1] != "비급여", r[0]))   # 비급여 먼저
    return rows


# =====================================================================
# [4] 대사 로직 (핵심)
# =====================================================================
def reconcile(exam_rows, billing_items_rows, device_to_codes, code_set,
              free_codes=None, exclude_codes=None, crm_exclude=None,
              exclude_devices=None, surgery_free=None, chart_set=None,
              dreamlens_set=None, bad_main_dx=None, dryeye_alerts=None,
              chojae_alerts=None, glaucoma_dx=None):
    """
    (환자번호, 날짜, 수납코드) 3-튜플 집합 비교 → 분류.
    무료 판정: 매핑표 fee_type=무료 코드 / pay_type=2 / 코드가 FREE 로 시작
    제외대상: 매핑표 exclude_flag=Y (검사기록 시스템 업로드 없는 장비 등) → 별도 표기
    """
    free_codes = free_codes or set()
    exclude_codes = exclude_codes or {}
    crm_exclude = crm_exclude or set()   # (환자, 날짜) - 검사 CRM 진행 건
    exclude_devices = exclude_devices or {}   # 정규화 장비키 -> 사유
    surgery_free = surgery_free or {}    # 환자 -> [(수술일, 프리만료일, 재수술여부)]
    chart_set = chart_set or set()       # (환자, 날짜) - EMR 차트(category_id=50) 존재
    dreamlens_set = dreamlens_set or set()  # (환자, 날짜) - 드림렌즈(D) → EMR차트누락 제외
    bad_main_dx = bad_main_dx or []      # 주상병 오류 (환자,날짜,상병) - H3588/H4019
    dryeye_alerts = dryeye_alerts or []  # 건조증 처방 상병누락 (환자,날짜,_,사유)
    chojae_alerts = chojae_alerts or []  # 초재진 오류 (환자,날짜,_,사유)
    FREE_PREFIX = "FREE"

    # --- K5M 특수 판정: 검사 개수만큼 정해진 코드가 있어야 정상 ---
    K5M_KEY = _canon_dev("K5M")
    K5M_EXPECTED = {
        1: ["E9006"],
        2: ["E9006", "E9006-1"],
        3: ["E9006", "E9006-1", "E9001"],
    }
    k5m_count = {}   # (환자, 날짜) -> K5M 검사 개수

    # 검사측: (환자, 날짜, 장비) 단위로 수집. 장비에 매핑된 코드 중
    # '하나라도' 청구되면 정상 → 대체코드(유료/무료/구코드) 오탐 방지
    exams, exam_unknown, crm_skipped = set(), set(), set()
    excluded_dev = set()
    for r in exam_rows:
        pno = (r.get("PATIENT_NO") or "").strip()
        date = (r.get("RECORD_BEGIN_DT") or "").strip()
        dev_raw = (r.get("CHECKUP_KIND_NM") or "").strip()
        if (pno, date) in crm_exclude:      # 검사 CRM 진행 → 대사 제외
            crm_skipped.add((pno, date, dev_raw))
            continue
        dev_key = _canon_dev(dev_raw)
        if dev_key in exclude_devices:     # 수납코드 미입력 장비 등 → 대사 제외
            excluded_dev.add((pno, date, DEVICE_DISPLAY.get(dev_key, dev_raw)))
            continue
        if dev_key == K5M_KEY:             # K5M 은 개수 기반 특수판정(아래) → 카운트만
            k5m_count[(pno, date)] = k5m_count.get((pno, date), 0) + 1
            continue
        if dev_key in device_to_codes:
            exams.add((pno, date, dev_key))
        else:
            exam_unknown.add((pno, date, dev_raw))

    # 수납측
    pay_set, free_set, free_visits = set(), set(), set()
    pay_unknown, excluded = set(), set()
    for r in billing_items_rows:
        pno = (r.get("patient_no") or "").strip()
        date = (r.get("visit_date") or "").strip()
        code = (r.get("billing_code") or "").strip().upper()
        type_no = str(r.get("type_no") or "").strip()

        if (pno, date) in crm_exclude:       # 검사 CRM 진행 → 대사 제외
            continue
        if code in exclude_codes:            # 제외대상 → 별도 표기, 대사 안 함
            excluded.add((pno, date, code))
            continue

        # 무료 판정: pay_type(G)=2(Free) 또는 코드가 FREE로 시작
        #  (pay_type 1=비급여는 환자가 낸 것 → 무료 아님, 정상 수납으로 처리)
        is_free = (code in free_codes) or (type_no == "2") or code.startswith(FREE_PREFIX)
        if is_free:
            free_visits.add((pno, date))
        if code in code_set:
            (free_set if is_free else pay_set).add((pno, date, code))
        else:
            if not is_free:
                pay_unknown.add((pno, date, code))

    # 장비 단위 판정
    normal, free_ok, missing = [], [], []
    overbilling = []   # K5M 등 초과청구
    optomap_check, glaucoma_check, meibo_check, dl_new_check = [], [], [], []   # 10/30 확인 분류
    oqas_check = []   # 11/09 오카스수납확인
    used_pay = set()
    # OCT(3D OCT / Cirrus OCT)는 복합청구(K9007+EZ902 필수) → 아래에서 특수 처리
    OCT_KEYS = {_canon_dev("3D OCT"), _canon_dev("Cirrus OCT")}
    CIRRUS_KEY = _canon_dev("Cirrus OCT")
    OCT_REQUIRED = ["K9007", "EZ902"]
    OCT_FREE = OCT_FREE_CODES
    # OCT + Optomap 같은 날 → 묶음청구(E9003+EZ902). Optomap 도 OCT 판정에서 함께 처리
    OPTOMAP_KEY = _canon_dev("Optomap")
    _oct_days = {(p, d) for (p, d, dk) in exams if dk in OCT_KEYS}
    oct_optomap_days = {(p, d) for (p, d, dk) in exams
                        if dk == OPTOMAP_KEY and (p, d) in _oct_days}
    # 2026-10-27 9월(사용 부서 확인 완료분) 재검토 반영
    #  · Slitlamp: 수납 안 해도 정상
    #  · AL-SCAN: 드림렌즈 방문(또는 같은 날 EZ901 수납)은 별도 수납 없음
    #  · 매핑 코드가 전부 무료인 장비(예: OPD-SCAN3=FREE99)는 미수납이어도 무료
    OPTIONAL_DEVICES = {_canon_dev("Slitlamp")}
    ALSCAN_KEY = _canon_dev("AL-SCAN")
    raw_paid = set()
    for r in billing_items_rows:
        _c = (r.get("billing_code") or "").strip().upper()
        _t = str(r.get("type_no") or "").strip()
        if _t != "2" and not _c.startswith(FREE_PREFIX):
            raw_paid.add(((r.get("patient_no") or "").strip(),
                          (r.get("visit_date") or "").strip(), _c))
    for pno, date, dev_key in sorted(exams):
        if dev_key in OCT_KEYS:
            continue   # OCT는 복합청구 특수판정(아래)에서 처리
        if dev_key == OPTOMAP_KEY and (pno, date) in oct_optomap_days:
            continue   # OCT+Optomap 묶음 → 아래 OCT 판정에서 처리
        dev = DEVICE_DISPLAY.get(dev_key, dev_key)
        codes = device_to_codes.get(dev_key, set())
        if OQAS_RULE_1109 and dev_key == _canon_dev("OQAS"):
            # 11/09: 기본세팅 FREE93. E9008 으로 받으면 오카스수납확인
            oqas_paid = [c for (pp, dd, c) in raw_paid if pp == pno and dd == date and c.startswith("E9008")]
            for c in set(codes) | set(oqas_paid) | {"FREE93"}:
                if (pno, date, c) in pay_set or (pno, date, c) in free_set or (pno, date, c) in raw_paid:
                    used_pay.add((pno, date, c))
            pay_unknown -= {(pno, date, c) for c in oqas_paid}
            if oqas_paid:
                oqas_check.append((pno, date, dev, f"{oqas_paid[0]} 수납 — 오카스 수납 확인"))
            elif (pno, date, "FREE93") in free_set or (pno, date, "FREE93") in raw_paid:
                free_ok.append((pno, date, dev, "FREE93"))
            elif (pno, date) in free_visits:
                free_ok.append((pno, date, dev, "(무료추정)"))
            else:
                missing.append((pno, date, dev, "누락: FREE93"))
            continue
        if ALSCAN_RULE_1030 and dev_key == ALSCAN_KEY:
            # 10/30: 기본 FREE97. K9006 수납이면 드림렌즈 신규 확인
            lens_new_paid = (pno, date, "K9006") in raw_paid
            for c in codes | {"K9006", "FREE97"}:
                if (pno, date, c) in pay_set or (pno, date, c) in free_set or (pno, date, c) in raw_paid:
                    used_pay.add((pno, date, c))
            if lens_new_paid:
                dl_new_check.append((pno, date, dev, "K9006 수납 — 드림렌즈 신규 확인"))
            other_paid = sorted(c for c in codes if c not in ("K9006", "FREE97")
                                and (pno, date, c) in pay_set)
            if (pno, date, "FREE97") in free_set or (pno, date, "FREE97") in raw_paid:
                free_ok.append((pno, date, dev, "FREE97"))
            elif other_paid:
                normal.append((pno, date, dev, other_paid[0]))
            elif lens_new_paid:
                pass                                   # 드림렌즈신규확인으로만 표시
            elif (pno, date) in free_visits:
                free_ok.append((pno, date, dev, "(무료추정)"))
            else:
                missing.append((pno, date, dev, "누락: FREE97"))
            continue
        hit_paid = {(pno, date, c) for c in codes if (pno, date, c) in pay_set}
        hit_free = {(pno, date, c) for c in codes if (pno, date, c) in free_set}
        if hit_paid:
            used_pay |= hit_paid
            normal.append((pno, date, dev, sorted(c for _, _, c in hit_paid)[0]))
        elif hit_free:
            free_ok.append((pno, date, dev, sorted(c for _, _, c in hit_free)[0]))
        elif (pno, date) in free_visits:      # 무료 청구 정황 → 무료로 간주
            free_ok.append((pno, date, dev, "(무료추정)"))
        elif SLITLAMP_OPTIONAL and dev_key in OPTIONAL_DEVICES:
            normal.append((pno, date, dev, "(수납 선택 장비)"))
        elif ALSCAN_DREAMLENS_OK and dev_key == ALSCAN_KEY and ((pno, date) in dreamlens_set
                                        or (pno, date, "EZ901") in raw_paid):
            normal.append((pno, date, dev, "(드림렌즈 — 별도 수납 없음)"))
        elif codes and all(c in free_codes or c.startswith(FREE_PREFIX) for c in codes):
            free_ok.append((pno, date, dev, "(무료 전용 장비)"))
        else:
            missing.append((pno, date, dev, ""))

    # --- OCT 복합청구 판정 (2026-10-26 사용 부서 조건표 반영) ---
    #  OCT 장비(검사기록 시스템 D OCT / DRI OCT / SD OCT = 3D OCT, Cirrus OCT)
    #   · OCT 단독           : K9007 + EZ902
    #   · OCT + Optomap 같은날: E9003 + EZ902  (Optomap 은 E9003 에 포함)
    #   · 무료: OCT 무료코드(FREE82/FREE96/FREE98) 또는 필수코드를 무료(유형2)로 청구
    #   · E9002 추가청구는 정상(사용됨 처리)
    #  변경점) 그날 '다른' 무료코드가 있다는 이유로 OCT 를 무료 처리하던 것 제거
    #          → OCT 수납(K9007·EZ902)이 '사용됨'으로 안 잡혀 검사기록없음으로 뜨던 원인
    #  변경점) 필수코드가 매핑표에 없어도 판정되도록 원본 수납내역으로 확인
    OCT_SET_SINGLE = ["K9007", "EZ902"]
    OCT_SET_OPTOMAP = ["E9003", "EZ902"]
    OCT_ALL_CODES = {"K9007", "EZ902", "E9003", "E9002"}
    OCT_CORE = ["K9007", "EZ902", "E9003"]   # 이 중 하나라도 있으면 정상
    oct_paid, oct_free = set(), set()
    for r in billing_items_rows:
        p = (r.get("patient_no") or "").strip(); d = (r.get("visit_date") or "").strip()
        c = (r.get("billing_code") or "").strip().upper()
        if (p, d) in crm_exclude or c in exclude_codes:
            continue
        t = str(r.get("type_no") or "").strip()
        f = (c in free_codes) or (t == "2") or c.startswith(FREE_PREFIX)
        (oct_free if f else oct_paid).add((p, d, c))
    oct_done = set()
    oct_visits = {(p, d, dk) for (p, d, dk) in exams if dk in OCT_KEYS}
    for pno, date, dev_key in sorted(oct_visits):
        if (pno, date) in oct_done:
            continue          # 같은 날 OCT 여러 장비 기록 → 한 번만 판정
        oct_done.add((pno, date))
        dev = DEVICE_DISPLAY.get(dev_key, dev_key)
        with_opt = (pno, date) in oct_optomap_days
        required = OCT_SET_OPTOMAP if with_opt else OCT_SET_SINGLE
        label = "+".join(required)
        if with_opt:
            dev = f"{dev}+Optomap"
        # 2026-10-27 9월 재검토: OCT 는 K9007 / EZ902 / E9003 중 하나라도 수납되면 정상
        #  (9월 확인 완료분에 드림렌즈 OCT=K9007 단독, Cirrus+시야=EZ902 단독 수납이 정상으로 확인됨
        #   → '둘 다 필수' 규칙은 실제 수납 방식과 맞지 않아 완화. 현업 담당자 확인 필요)
        free_hit = [c for c in sorted(OCT_FREE) if (pno, date, c) in oct_free]
        paid_core = [c for c in OCT_CORE if (pno, date, c) in oct_paid]
        free_core = [c for c in OCT_CORE if (pno, date, c) in oct_free]
        for c in OCT_ALL_CODES | set(free_hit):
            if (pno, date, c) in oct_paid or (pno, date, c) in oct_free:
                used_pay.add((pno, date, c))
        if OCT_RULE_1030:
            # 10/30: 기본 K9007+EZ902 / K9007 없으면 옵토맵 확인 / E9002 있으면 녹내장 확인
            has = lambda c: (pno, date, c) in oct_paid or (pno, date, c) in oct_free
            if (pno, date, "E9002") in oct_paid and not (
                    GLAUCOMA_DX_OK and (pno, date) in (glaucoma_dx or set())):
                glaucoma_check.append((pno, date, dev, "E9002 수납(녹내장 상병 없음) — 망막 급여 확인"))
            if free_hit and not paid_core:
                free_ok.append((pno, date, dev, "(무료) " + ",".join(free_hit)))
            elif has("K9007") and has("EZ902"):
                (normal if paid_core else free_ok).append((pno, date, dev, "K9007+EZ902"))
            elif not has("K9007") and (has("EZ902") or has("E9003") or has("E9002")):
                got = "+".join(c for c in ("EZ902", "E9003", "E9002") if has(c))
                if dev_key == CIRRUS_KEY and has("EZ902"):
                    # 11/02 확정: Cirrus OCT 중 한 가지만 검사하면 EZ902 만 수납 → 정상
                    (normal if paid_core else free_ok).append((pno, date, dev, got + " (Cirrus 단일 검사)"))
                elif OPTOMAP_EXAM_OK and with_opt:
                    (normal if paid_core else free_ok).append((pno, date, dev, got))
                else:
                    optomap_check.append((pno, date, dev, f"K9007 없음({got}, Optomap 기록 없음) — 옵토맵 확인"))
            elif has("K9007") and (pno, date) in dreamlens_set:
                # 11/02 확정: 드림렌즈 고객은 K9007 만 수납 → 정상
                normal.append((pno, date, dev, "K9007 (드림렌즈)"))
            elif has("K9007"):
                missing.append((pno, date, dev, "누락: EZ902"))
            elif (pno, date) in free_visits:
                free_ok.append((pno, date, dev, "(무료추정)"))
            else:
                missing.append((pno, date, dev, "누락: K9007, EZ902"))
            continue
        if not OCT_ANY_CODE_OK:   # 원래 규칙(스위치): 필수 코드 둘 다
            req_paid = [c for c in required if (pno, date, c) in oct_paid]
            req_free = [c for c in required if (pno, date, c) in oct_free]
            have = set(req_paid) | set(req_free)
            if free_hit and not req_paid:
                free_ok.append((pno, date, dev, "(무료) " + ",".join(free_hit)))
            elif len(have) == len(required):
                (normal if req_paid else free_ok).append((pno, date, dev, label))
            elif not have and not paid_core and (pno, date) in free_visits:
                free_ok.append((pno, date, dev, "(무료추정)"))
            else:
                missing.append((pno, date, dev, "누락: " + ", ".join(c for c in required if c not in have)))
            continue
        if paid_core:
            normal.append((pno, date, dev, "+".join(paid_core + [c for c in free_core if c not in paid_core])))
            continue
        if free_hit or free_core:
            free_ok.append((pno, date, dev, "(무료) " + ",".join(free_hit + free_core)))
            continue
        any_oct = any((pno, date, c) in oct_paid or (pno, date, c) in oct_free
                      for c in OCT_ALL_CODES)
        if not any_oct and (pno, date) in free_visits:
            free_ok.append((pno, date, dev, "(무료추정)"))
            continue
        missing.append((pno, date, dev, "누락: OCT 수납 없음(K9007·EZ902·E9003)"))
    # OCT 판정에 쓰인 코드는 '미매핑 코드'에서도 빼기 (E9003 등 매핑표 밖 코드)
    pay_unknown -= {t for t in used_pay if t[2] in OCT_ALL_CODES}

    # --- K5M 개수 기반 판정 (부족 + 초과 모두 확인) ---
    #  기대: n개 → E9006 / E9006,E9006-1 / E9006,E9006-1,E9001
    #  부족: 기대코드가 빠짐 / 초과: 기대 외 K5M코드가 더 있음
    #  단, E9001 는 Slitlamp 와 공용이므로 그날 Slitlamp 검사가 없을 때만 초과로 봄
    K5M_ALL = ["E9006", "E9006-1", "E9001"]
    slitlamp_key = _canon_dev("Slitlamp")
    slitlamp_visits = {(p, d) for (p, d, dk) in exams if dk == slitlamp_key}
    # 2026-10-27 9월 재검토: K5M 은 E9006 이 있으면 정상, 추가코드(E9006-1·E9001)는 판정 안 함
    #  (확인 완료분에서 추가코드(E9006-1·E9001) 수납이 모두 정상으로 확인 → 개수 판정·초과청구 해제)
    for (pno, date), n in sorted(k5m_count.items()):
        n = min(n, 3)
        paid = [c for c in K5M_ALL if (pno, date, c) in pay_set or (pno, date, c) in raw_paid]
        freed = [c for c in K5M_ALL if (pno, date, c) in free_set]
        for c in paid + freed:
            used_pay.add((pno, date, c))
        if K5M_RULE_1030:
            # 10/30: 기본 E9006+E9006-1 / E9001 있으면 MEIBO 확인(그날 Slitlamp 검사 없을 때)
            if "E9001" in paid and (pno, date) not in slitlamp_visits:
                meibo_check.append((pno, date, f"K5M({n}건)", "E9001 수납 — MEIBO 확인"))
            # 11/02 확정: K5M 은 3가지 검사(BUT=E9006 / E9006-1 / MEIBO=E9001) 중 한 것만큼 수납
            #   → 검사기록 시스템 K5M 기록 수(n)만큼 코드가 있으면 정상. BUT(E9006)는 필수
            k5m_codes = [c for c in ("E9006", "E9006-1", "E9001") if c in paid or c in freed]
            if not paid and (freed or (pno, date) in free_visits):
                free_ok.append((pno, date, f"K5M({n}건)", "(무료) " + ", ".join(freed)))
            elif "E9006" not in k5m_codes:
                missing.append((pno, date, f"K5M({n}건)", "누락: E9006(BUT)"))
            elif len(k5m_codes) < n:
                missing.append((pno, date, f"K5M({n}건)",
                                f"검사 {n}건인데 수납 {len(k5m_codes)}건({', '.join(k5m_codes)})"))
            else:
                normal.append((pno, date, f"K5M({n}건)", ", ".join(paid)))
            continue
        if not K5M_E9006_ONLY:   # 원래 규칙(스위치): 개수별 기대코드 + 초과청구
            expect = K5M_EXPECTED[n]
            lack = [c for c in expect if c not in paid]
            extra = [c for c in paid if c not in expect
                     and not (c == "E9001" and (pno, date) in slitlamp_visits)]
            if lack and not paid and ("E9006" in freed or (pno, date) in free_visits):
                free_ok.append((pno, date, f"K5M({n}건)", "(무료) " + ", ".join(freed)))
            elif lack:
                missing.append((pno, date, f"K5M({n}건)", "누락: " + ", ".join(lack)))
            elif extra:
                overbilling.append((pno, date, f"K5M({n}건)", "초과: " + ", ".join(extra)))
            else:
                normal.append((pno, date, f"K5M({n}건)", ", ".join(paid)))
            continue
        if "E9006" in paid:
            normal.append((pno, date, f"K5M({n}건)", ", ".join(paid)))
        elif "E9006" in freed or (pno, date) in free_visits:
            free_ok.append((pno, date, f"K5M({n}건)", "(무료) " + ", ".join(freed)))
        else:
            missing.append((pno, date, f"K5M({n}건)", "누락: E9006"))

    # 검사기록없음: 유료 수납인데 어떤 검사와도 매칭 안 된 것
    pay_only = sorted(pay_set - used_pay)

    # 무료(FREE) 수납인데 그날 매칭되는 검사가 없는 것도 검사기록없음에 포함
    #  (매핑표에 있는 무료코드만 free_set에 있으므로 비검사 무료는 대상 아님)
    expected_by_visit = {}
    for (p, d, dk) in exams:
        for c in device_to_codes.get(dk, set()):
            expected_by_visit.setdefault((p, d), set()).add(c)
    free_orphan = sorted(
        (p, d, c) for (p, d, c) in free_set
        if c not in expected_by_visit.get((p, d), set()))
    # 2026-10-27 9월 재검토: 무료코드는 검사기록이 없어도 금액 영향이 없어 검사기록없음에서 제외
    #  (수술 후 무료 패키지·검사 업로드 없는 무료코드). 참고용으로만 결과에 남김
    free_no_exam = free_orphan
    # E9006(눈물분비기능검사)은 K5M 없이 수기로도 하는 검사 → 단독 수납 정상
    pay_only = [t for t in pay_only if t[2] not in NO_EXAM_OK_CODES]

    # --- Pentacam 검사 + EZ901 수납 → '약물치료확인' (2026-10-26 현업 담당자 피드백) ---
    #  Pentacam 을 EZ901(TOPO) 코드로 받은 경우 약물치료 여부 확인 대상.
    #  해당 (환자,날짜)의 Pentacam 수납누락 / EZ901 검사기록없음 / EZ901로 잡힌 정상은
    #  이 분류로 옮겨 중복 표시를 막는다.
    PENTA_KEY = _canon_dev("Pentacam HR")
    PENTA_DEV = DEVICE_DISPLAY.get(PENTA_KEY, "Pentacam HR")
    DRUG_CODE = "EZ901"
    penta_visits = {(p, d) for (p, d, dk) in exams if dk == PENTA_KEY}
    #  EZ901 이 매핑표에 없어도 잡히도록 원본 수납내역(oct_paid: 유료 전체 코드)으로 확인
    drug_visits = {(p, d) for (p, d, c) in oct_paid
                   if c == DRUG_CODE and (p, d) in penta_visits}
    penta_topo = set()
    if not DRUG_INCLUDE_FREE84:   # FREE84+EZ901 = Pentacam+Topo 정상 수납 (10/30 확정)
        penta_topo = {(p, d) for (p, d) in drug_visits
                      if (p, d, "FREE84") in oct_free or (p, d, "FREE84") in oct_paid}
        drug_visits -= penta_topo
    if penta_topo:   # EZ901 이 검사기록없음·미매핑으로 남지 않게 정리하고 정상으로 표시
        pay_only = [t for t in pay_only if not ((t[0], t[1]) in penta_topo and t[2] == DRUG_CODE)]
        pay_unknown -= {(p, d, DRUG_CODE) for (p, d) in penta_topo}
        normal.extend((p, d, "Pentacam+Topo", "FREE84+EZ901") for (p, d) in sorted(penta_topo))
    drug_check = [(p, d, PENTA_DEV, "EZ901 수납 — 약물치료 확인")
                  for (p, d) in sorted(drug_visits)]
    if drug_visits:
        missing = [it for it in missing
                   if not ((it[0], it[1]) in drug_visits and it[2] == PENTA_DEV)]
        normal = [it for it in normal
                  if not ((it[0], it[1]) in drug_visits and it[2] == PENTA_DEV
                          and it[3] == DRUG_CODE)]
        pay_only = [t for t in pay_only
                    if not ((t[0], t[1]) in drug_visits and t[2] == DRUG_CODE)]
        pay_unknown -= {(p, d, DRUG_CODE) for (p, d) in drug_visits}

    # --- 수술 프리 기간 필터 ---
    #  수납누락으로 잡힌 건 중, 그 환자·검사일이 수술 프리 기간이면
    #  검사가 무료(기본진료비만)인 게 정상 → 수납누락에서 빼고 '수술프리'로 분류
    real_missing, surgery_free_items = [], []
    for item in missing:
        pno, date = item[0], item[1]
        if _is_surgery_free(pno, date, surgery_free):
            surgery_free_items.append(item)
        else:
            real_missing.append(item)
    missing = real_missing

    # --- EMR 차트(category_id=50) → 검사청구 대사 (한 방향만) ---
    #  검사관련 유료수납이 있는데 그날 EMR 차트가 없으면 'EMR차트누락'.
    #  (반대방향 '청구없음(차트O)'은 검사 안하는 외래가 대량 오탐되어 제거함)
    billed_visits = {(p, d) for (p, d, c) in pay_set}
    emr_chart_missing = sorted(
        (p, d, "검사청구있음", "EMR차트(소견·증상) 없음")
        for (p, d) in (billed_visits - chart_set - dreamlens_set))

    return {
        "정상": normal,
        "무료검사": free_ok,
        "수술프리": surgery_free_items,
        "수납누락": missing,
        "초과청구": overbilling,
        "검사기록없음": [(p, d, c, "") for p, d, c in pay_only],
        "EMR차트누락": emr_chart_missing,
        "주상병오류": [(p, d, code, "주상병 부적합") for (p, d, code) in bad_main_dx],
        "건조증상병누락": list(dryeye_alerts),
        "초재진오류": list(chojae_alerts),
        "약물치료확인": drug_check,
        "옵토맵확인": optomap_check,
        "망막급여확인": glaucoma_check,
        "MEIBO확인": meibo_check,
        "드림렌즈신규확인": dl_new_check,
        "오카스수납확인": oqas_check,
        "기본검사확인": [],
        "GAT차팅확인": [],
        "BUT차팅확인": [],
        "GAT수납확인": [],
        "제외대상": sorted(excluded),
        "제외_CRM검사": sorted(crm_skipped),
        "제외_장비": sorted(excluded_dev),
        "정보없음_검사측": sorted(exam_unknown),
        "정보없음_수납측": sorted(pay_unknown),
    }


# =====================================================================
# [5] 리포트 출력
# =====================================================================
def print_report(result, date_str):
    code_name = _code_names()
    print(f"\n{'='*60}")
    print(f"  EMR 마감검수 대사 리포트 — {date_str}")
    print(f"{'='*60}")
    print(f"  정상(검사○수납○)      : {len(result['정상'])} 건")
    print(f"  🆓 무료검사(pay_type=1)  : {len(result['무료검사'])} 건  ← 수납누락 아님")
    print(f"  ⚠️ 수납누락(검사○수납✗) : {len(result['수납누락'])} 건  ← 수익 누수 점검")
    print(f"  ⚠️ 검사기록없음(검사✗수납○): {len(result['검사기록없음'])} 건")
    print(f"  ⛔ 제외대상(검사기록 시스템 업로드 없는 장비): {len(result['제외대상'])} 건  ← 대사 제외, 참고용")
    print(f"  ⛔ 제외-검사CRM 진행건(visit_type=M): {len(result.get('제외_CRM검사', []))} 건  ← 대사 제외")
    print(f"  ⛔ 제외-수납코드 미입력 장비(ARGOS 등): {len(result.get('제외_장비', []))} 건  ← 대사 제외")
    print(f"  ❔ 정보없음-검사측(기준표에 없는 장비): {len(result['정보없음_검사측'])} 건")
    print(f"  ❔ 정보없음-수납측(기준표에 없는 코드): {len(result['정보없음_수납측'])} 건")

    if result["수납누락"]:
        print(f"\n  [수납누락 상세] — 검사했으나 청구 안 됨")
        print(f"  {'환자번호':<12}{'날짜':<12}{'장비':<16}기대코드")
        for pno, date, dev, code in result["수납누락"]:
            exp = ", ".join(sorted(_dev_codes().get(_canon_dev(dev), []))[:3])
            print(f"  {pno:<12}{date:<12}{dev:<16}{exp}")

    if result["검사기록없음"]:
        print(f"\n  [검사기록없음 상세] — 청구됐으나 검사데이터 없음")
        print(f"  {'환자번호':<12}{'날짜':<12}{'코드':<8}명칭")
        for pno, date, code, _ in result["검사기록없음"]:
            print(f"  {pno:<12}{date:<12}{code:<8}{code_name.get(code,'')}")

    if result["정보없음_검사측"]:
        print(f"\n  [정보없음-검사측] — 기준표에 없는 검사기록 시스템 장비")
        print(f"  {'환자번호':<12}{'날짜':<12}장비명")
        for pno, date, dev in result["정보없음_검사측"]:
            print(f"  {pno:<12}{date:<12}{dev}")

    if result["정보없음_수납측"]:
        # 검사무관 코드(진료비·약제 등)가 많을 수 있어 콘솔은 표본 10건만
        print(f"\n  [정보없음-수납측] — 기준표에 없는 처방코드 (표본, 전체는 CSV)")
        print(f"  {'환자번호':<12}{'날짜':<12}코드")
        for pno, date, code in result["정보없음_수납측"][:10]:
            print(f"  {pno:<12}{date:<12}{code}")
        if len(result["정보없음_수납측"]) > 10:
            print(f"  ... 외 {len(result['정보없음_수납측'])-10} 건 (CSV 참조)")
    print()


def write_report_csv(result, date_str, path=None):
    path = path or f"reconcile_{date_str}.csv"
    code_name = _code_names()
    # 엑셀 등에서 같은 파일을 열어둔 경우 쓰기 잠김(PermissionError) → 시각 붙여 저장
    try:
        open(path, "a").close()
    except PermissionError:
        from datetime import datetime
        stamp = datetime.now().strftime("%H%M%S")
        base = path[:-4] if path.lower().endswith(".csv") else path
        path = f"{base}_{stamp}.csv"
        print(f"  [알림] 기존 CSV가 열려 있어 새 파일로 저장합니다: {path}")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["구분", "환자번호", "날짜", "수납코드/장비", "명칭"])
        # 대사 분류 (코드 기준)
        for cat in ["수납누락", "검사기록없음", "정상", "무료검사"]:
            for pno, date, a, b in result[cat]:
                if cat == "검사기록없음":
                    w.writerow([cat, pno, date, a, code_name.get(a, "")])
                else:
                    w.writerow([cat, pno, date, b or "(없음)", a])
        for pno, date, code in result["제외대상"]:
            w.writerow(["제외대상", pno, date, code, code_name.get(code, "")])
        for pno, date, dev in result.get("제외_CRM검사", []):
            w.writerow(["제외(검사CRM)", pno, date, dev, "검사 CRM 진행건"])
        for pno, date, dev in result.get("제외_장비", []):
            w.writerow(["제외(수납코드 미입력 장비)", pno, date, dev, "수납코드 미입력"])
        # 정보없음-검사측: 세번째 값이 장비명 (명칭은 정보없음)
        for pno, date, dev in result["정보없음_검사측"]:
            w.writerow(["정보없음(검사측)", pno, date, dev, "정보없음"])
        # 정보없음-수납측: 기준표에 없는 코드 (명칭은 정보없음)
        for pno, date, code in result["정보없음_수납측"]:
            w.writerow(["정보없음(수납측)", pno, date, code, "정보없음"])
    return path


_DEV_CACHE = None
def _dev_codes(path=None):
    global _DEV_CACHE
    if path is None:
        path = _resolve_path("exam_emr_mapping.csv")
    if _DEV_CACHE is None:
        _DEV_CACHE = {}
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                d = (row.get("exam_device") or "").strip()
                c = (row.get("billing_code") or "").strip().upper()
                if d and c and d != "해당없음" and (row.get("exclude_flag") or "").strip().upper() != "Y":
                    _DEV_CACHE.setdefault(_canon_dev(d), []).append(c)
    return _DEV_CACHE


_MAP_CACHE = None
def _code_names(path=None):
    global _MAP_CACHE
    if path is None:
        path = _resolve_path("exam_emr_mapping.csv")
    if _MAP_CACHE is None:
        _MAP_CACHE = {}
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                c = row["billing_code"].strip().upper()
                if c:
                    _MAP_CACHE[c] = row["billing_name"].strip()
    return _MAP_CACHE


# =====================================================================
# 실운영 진입점 (연동부 채운 뒤 사용)
# =====================================================================
def run_daily(date_str, base_url, conn):
    device_to_codes, code_set, free_codes, exclude_codes, exclude_devices = load_mapping()
    exam_rows = fetch_exam(date_str, base_url)
    billing_items_rows = fetch_billing_items(date_str, conn)
    crm_exclude = fetch_crm_exclusions(date_str, conn)
    result = reconcile(exam_rows, billing_items_rows, device_to_codes, code_set,
                       free_codes, exclude_codes, crm_exclude, exclude_devices)
    print_report(result, date_str)
    out = write_report_csv(result, date_str)
    print(f"  리포트 저장: {out}")
    return result


# =====================================================================
# 로직 검증용 샘플 (실데이터 없이 로직만 확인)
# =====================================================================
def _demo():
    device_to_codes, code_set, free_codes, exclude_codes, exclude_devices = load_mapping()
    date = "2026-06-20"

    # 검사기록 시스템 검사측 샘플 (환자번호 공백패딩 일부러 포함)
    exam_rows = [
        {"PATIENT_NO": "10001   ", "RECORD_BEGIN_DT": date, "CHECKUP_KIND_NM": "Slitlamp"},     # 정상 매칭 예정
        {"PATIENT_NO": "10002",    "RECORD_BEGIN_DT": date, "CHECKUP_KIND_NM": "Cirrus OCT"},   # 복합청구(3코드), 일부만 수납 → 부분 누락
        {"PATIENT_NO": "10003",    "RECORD_BEGIN_DT": date, "CHECKUP_KIND_NM": "OQAS"},         # 검사만, 수납없음 → 수납누락
        {"PATIENT_NO": "10004",    "RECORD_BEGIN_DT": date, "CHECKUP_KIND_NM": "TOPO"},         # 정상 매칭 예정
        {"PATIENT_NO": "10007",    "RECORD_BEGIN_DT": date, "CHECKUP_KIND_NM": "새검사장비XY"},  # 기준표에 없음 → 정보없음(검사측)
        {"PATIENT_NO": "10008",    "RECORD_BEGIN_DT": date, "CHECKUP_KIND_NM": "Pentacam HR"},  # 무료검사(유형1) → 수납누락 아님
        {"PATIENT_NO": "10009",    "RECORD_BEGIN_DT": date, "CHECKUP_KIND_NM": "CASIA2"},
        {"PATIENT_NO": "10011",    "RECORD_BEGIN_DT": date, "CHECKUP_KIND_NM": "Slitlamp"},   # 검사CRM 진행 → 제외
        {"PATIENT_NO": "10012",    "RECORD_BEGIN_DT": date, "CHECKUP_KIND_NM": "ARGOS"},      # 수납코드 미입력 장비 → 제외       # 무료(FREE85로 청구) → 무료검사
    ]
    # EMR 수납측 샘플 (type_no: pay_type, 1=무료)
    billing_items_rows = [
        {"patient_no": "10001", "visit_date": date, "billing_code": "E9001", "type_no": "0"},  # Slitlamp 정상(유료)
        {"patient_no": "10002", "visit_date": date, "billing_code": "K9007", "type_no": "0"},  # Cirrus 중 1개만 청구
        {"patient_no": "10002", "visit_date": date, "billing_code": "EZ902", "type_no": "0"},  # Cirrus 중 2개째 (E9002 누락)
        {"patient_no": "10004", "visit_date": date, "billing_code": "EZ901", "type_no": "0"},  # TOPO 정상
        {"patient_no": "10005", "visit_date": date, "billing_code": "E9004", "type_no": "0"},  # 수납만, 검사없음 → 검사기록없음
        {"patient_no": "10006", "visit_date": date, "billing_code": "99999", "type_no": "0"},  # 비검사 유료코드 → 정보없음(수납측)
        {"patient_no": "10008", "visit_date": date, "billing_code": "FREE84", "type_no": "1"},  # Pentacam 무료(유형1)
        {"patient_no": "10009", "visit_date": date, "billing_code": "FREE94", "type_no": "0"}, # CASIA 무료(매핑표 무료코드)
        {"patient_no": "10010", "visit_date": date, "billing_code": "K9002", "type_no": "0"},  # 세극등-검사기록 시스템 업로드 없음 → 제외대상
    ]

    crm_exclude = {("10011", date)}   # 데모: 검사 CRM 진행 환자
    result = reconcile(exam_rows, billing_items_rows, device_to_codes, code_set,
                       free_codes, exclude_codes, crm_exclude, exclude_devices)
    print_report(result, date)


def _load_env(path=None):
    """의존성 없이 .env 파일을 읽어 dict로 반환 (python-dotenv 불필요)."""
    if path is None:
        path = _resolve_path(".env")
    env = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    # 시스템 환경변수가 있으면 우선
    for k in list(env.keys()):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


# =====================================================================
# 실행부 (.env 에서 접속정보 로드)
# =====================================================================

# ==================== [2] 뷰 (화면 데이터 가공) ====================
# ---------------------------------------------------------------------
# 분류 → 화면 그룹 정의
# ---------------------------------------------------------------------
GROUP_CONFIRM = ["수납누락", "초과청구", "검사기록없음", "EMR차트누락", "주상병오류", "건조증상병누락", "초재진오류", "약물치료확인",
                 "옵토맵확인", "망막급여확인", "MEIBO확인", "드림렌즈신규확인",
                 "오카스수납확인", "기본검사확인", "GAT차팅확인", "BUT차팅확인", "GAT수납확인"]   # ⚠️ 확인 필요
GROUP_INFO    = ["정보없음_검사측", "정보없음_수납측"]  # ❔ 참고(매핑 미완)
GROUP_OK      = ["정상", "무료검사", "수술프리", "제외대상", "제외_CRM검사", "제외_장비"]  # ✅ 정상/제외

LABELS = {
    "수납누락": "수납누락(검사O 수납X)",
    "초과청구": "초과청구(검사보다 많이 청구)",
    "검사기록없음": "검사기록없음(수납O 검사X)",
    "EMR차트누락": "EMR차트누락(청구O 차트X)",
    "주상병오류": "주상병오류(H3588/H4019 주상병)",
    "건조증상병누락": "건조증상병누락(H1618·H0411)",
    "초재진오류": "초재진오류(초/재진 잘못 입력)",
    "약물치료확인": "약물치료확인(Pentacam → EZ901 수납)",
    "옵토맵확인": "옵토맵확인(OCT K9007 없음)",
    "망막급여확인": "망막급여확인(OCT E9002, 녹내장 상병 없음)",
    "MEIBO확인": "MEIBO확인(K5M E9001 수납)",
    "드림렌즈신규확인": "드림렌즈신규확인(AL-SCAN K9006 수납)",
    "오카스수납확인": "오카스수납확인(OQAS E9008 수납)",
    "기본검사확인": "기본검사확인(K9002·K9001·K9003 누락)",
    "GAT차팅확인": "GAT차팅확인(K9004 수납, 닥터소견에 GAT 없음)",
    "BUT차팅확인": "BUT차팅확인(세극등 EY901·K9005 수납)",
    "GAT수납확인": "GAT수납확인(닥터소견 GAT, K9004 수납 없음)",
    "정보없음_검사측": "정보없음-검사측(미매핑 장비)",
    "정보없음_수납측": "정보없음-수납측(미매핑 코드)",
    "정상": "정상",
    "무료검사": "무료검사",
    "수술프리": "수술프리(수술 후 기간)",
    "제외대상": "제외-업로드없는코드",
    "제외_CRM검사": "제외-검사CRM",
    "제외_장비": "제외-수납코드 미입력장비",
}


def _row_to_display(cat, tup):
    """분류별 튜플을 (환자번호, 날짜, 장비/코드, 명칭/사유) 4칸으로 통일."""
    if cat in ("정상", "무료검사", "수납누락", "초과청구", "수술프리",
               "EMR차트누락", "주상병오류", "건조증상병누락", "초재진오류",
               "약물치료확인", "옵토맵확인", "망막급여확인", "MEIBO확인",
               "드림렌즈신규확인", "오카스수납확인", "기본검사확인", "GAT차팅확인", "BUT차팅확인", "GAT수납확인"):  # (pno, date, dev/키, code/사유)
        pno, date, a, b = tup
        return pno, date, a, (b or "-")
    if cat == "검사기록없음":                         # (pno, date, code, "")
        pno, date, code, _ = tup
        return pno, date, code, _code_names().get(code, "")
    if cat in ("정보없음_검사측", "제외_CRM검사", "제외_장비"):  # (pno, date, dev)
        pno, date, dev = tup
        return pno, date, dev, ""
    # 제외대상, 정보없음_수납측: (pno, date, code)
    pno, date, code = tup
    return pno, date, code, _code_names().get(code, "")


def build_tables(result):
    """
    화면 그룹별 표 데이터 생성.
    반환: {"확인필요":[(구분,환자,날짜,장비/코드,명칭)...], "참고":[...], "정상제외":[...]}
    """
    def collect(cats):
        out = []
        for cat in cats:
            for tup in result.get(cat, []):
                pno, date, key, name = _row_to_display(cat, tup)
                out.append((LABELS.get(cat, cat), pno, date, key, name))
        return out
    return {
        "확인필요": collect(GROUP_CONFIRM),
        "참고": collect(GROUP_INFO),
        "정상제외": collect(GROUP_OK),
    }


def build_confirm_by_patient(result):
    """
    확인필요 항목을 차트번호(+날짜) 단위로 묶는다.
    반환: [(차트번호, 날짜, 대표문제, 문제유형, 건수)] — 건수 많은 순.
      대표문제 : 그 환자의 첫 항목(수납누락 우선) 명칭/코드
      문제유형 : '수납누락' / '검사기록없음' / '수납누락·검사기록없음'
    """
    from collections import defaultdict
    grp = defaultdict(list)   # (pno, date) -> [(cat_label, key, name)]
    for cat in GROUP_CONFIRM:
        for tup in result.get(cat, []):
            pno, date, key, name = _row_to_display(cat, tup)
            grp[(pno, date)].append((LABELS.get(cat, cat), key, name))

    rows = []
    for (pno, date), items in grp.items():
        types = []
        checks = [
            ("수납누락", "수납누락"),
            ("초과청구", "초과청구"),
            ("검사기록없음", "검사기록없음"),
            ("EMR차트누락", "EMR차트누락"),
            ("주상병오류", "주상병오류"),
            ("건조증상병누락", "건조증상병누락"),
            ("초재진오류", "초재진오류"),
            ("약물치료확인", "약물치료확인"),
            ("옵토맵확인", "옵토맵확인"),
            ("망막급여확인", "망막급여확인"),
            ("MEIBO확인", "MEIBO확인"),
            ("드림렌즈신규확인", "드림렌즈신규확인"),
            ("오카스수납확인", "오카스수납확인"),
            ("기본검사확인", "기본검사확인"),
            ("GAT차팅확인", "GAT차팅확인"),
            ("BUT차팅확인", "BUT차팅확인"),
            ("GAT수납확인", "GAT수납확인"),
        ]
        for kw, label in checks:
            if any(kw in c for c, _, _ in items):
                types.append(label)
        type_str = "·".join(types)
        # 대표 문제: 수납누락 > 초과청구 > EMR차트누락 > 첫 항목
        rep = None
        for kw in ("수납누락", "초과청구", "EMR차트누락"):
            for c, key, name in items:
                if kw in c:
                    rep = (c, key, name); break
            if rep:
                break
        if rep is None:
            rep = items[0]
        c, key, name = rep
        if name and name != "-":
            rep_str = name
        elif "수납누락" in c:
            rep_str = f"{key} — 수납 없음"   # 11/19: 일반 장비 수납누락이 '-'로 보이던 것 보정
        else:
            rep_str = key or "-"
        rows.append((pno, date, rep_str, type_str, len(items)))

    # 정렬: 수납누락 포함 우선 → 건수 많은 순
    rows.sort(key=lambda r: (("수납누락" not in r[3]), -r[4], r[0]))
    return rows


def build_ok_by_patient(result):
    """
    정상/제외 항목을 차트번호(+날짜) 단위로 묶는다.
    반환: [(차트번호, 날짜, 대표 구분, 항목요약, 건수)]
      대표 구분 : 그 환자의 첫 항목 구분(정상 우선)
      항목요약  : 구분별 건수 요약 (예: '정상 3')
    """
    from collections import defaultdict
    grp = defaultdict(list)   # (pno,date) -> [cat_label,...]
    for cat in GROUP_OK:
        for tup in result.get(cat, []):
            pno, date, key, name = _row_to_display(cat, tup)
            grp[(pno, date)].append(LABELS.get(cat, cat))

    rows = []
    for (pno, date), cats in grp.items():
        from collections import Counter
        cnt = Counter(cats)
        # 대표: 정상 > 무료검사 > 기타 순
        order = ["정상", "무료검사"]
        rep = None
        for o in order:
            if o in cnt:
                rep = o; break
        if rep is None:
            rep = cats[0]
        summary = ", ".join(f"{k} {v}" for k, v in cnt.most_common())
        rows.append((pno, date, rep, summary, len(cats)))
    rows.sort(key=lambda r: (r[0]))
    return rows


def build_info_by_device(result):
    """
    참고(미매핑) 항목을 장비/코드 단위로 묶는다.
    반환: [(장비/코드, 구분, 환자수, 건수)]  — 건수 많은 순.
      정보없음_검사측 → 장비명 기준, 정보없음_수납측 → 코드 기준
    """
    from collections import defaultdict
    grp = defaultdict(lambda: {"cat": "", "patients": set(), "count": 0})
    for cat in GROUP_INFO:
        for tup in result.get(cat, []):
            pno, date, key, name = _row_to_display(cat, tup)
            g = grp[(LABELS.get(cat, cat), key)]
            g["cat"] = LABELS.get(cat, cat)
            g["patients"].add(pno)
            g["count"] += 1

    rows = []
    for (catlabel, key), g in grp.items():
        rows.append((key, catlabel, len(g["patients"]), g["count"]))
    rows.sort(key=lambda r: (-r[3], r[0]))
    return rows


def summary_counts(result):
    """상단 요약용 건수."""
    return {LABELS.get(k, k): len(v) for k, v in result.items()
            if not k.startswith("_")}


def patient_problems(result, pno, date):
    """
    이 환자·날짜에서 '문제로 잡힌' 항목을 추린다.
    - prob_devices : 수납누락으로 잡힌 검사장비(정규화키)  → 검사 내역에서 강조
    - prob_codes   : 검사기록없음으로 잡힌 수납코드          → 수납 내역에서 강조
    """
    prob_devices, prob_codes = set(), set()
    for tup in result.get("수납누락", []):
        p, d, dev, code = tup
        if p == pno and d == date:
            prob_devices.add(_canon_dev(dev))
    for tup in result.get("검사기록없음", []):
        p, d, code, _ = tup
        if p == pno and d == date:
            prob_codes.add(code)
    return prob_devices, prob_codes


def patient_detail(pno, date, exam_rows, billing_items_rows, result=None):
    """
    더블클릭 상세: 특정 환자·날짜의 검사(검사기록 시스템)와 수납(EMR) 원자료.
    result 를 주면, 문제로 잡힌 검사/수납 항목에 '문제'=True 를 표시한다.
    환자번호는 공백 차이 무시하고 비교.
    """
    p = (pno or "").strip()
    prob_devices, prob_codes = (set(), set())
    if result is not None:
        prob_devices, prob_codes = patient_problems(result, p, date)

    exams, pays = [], []
    for r in exam_rows:
        if (r.get("PATIENT_NO") or "").strip() == p and (r.get("RECORD_BEGIN_DT") or "").strip() == date:
            dev = (r.get("CHECKUP_KIND_NM") or "").strip()
            exams.append({
                "장비": dev,
                "검사일": (r.get("RECORD_BEGIN_DT") or "").strip(),
                "검사ID": (r.get("CHECKUP_RECORD_ID") or "").strip(),
                "검사자": (r.get("OPERATOR_NM") or "").strip(),
                "문제": _canon_dev(dev) in prob_devices,   # 수납누락으로 잡힌 검사
            })
    for r in billing_items_rows:
        if (r.get("patient_no") or "").strip() == p and (r.get("visit_date") or "").strip() == date:
            code = (r.get("billing_code") or "").strip().upper()
            pays.append({
                "수납코드": code,
                "명칭": _code_names().get(code, ""),
                "유형번호": str(r.get("type_no") or "").strip(),
                "문제": code in prob_codes,                 # 검사기록없음으로 잡힌 수납
            })
    return {"환자번호": p, "날짜": date, "검사": exams, "수납": pays,
            "문제검사수": sum(1 for e in exams if e["문제"]),
            "문제수납수": sum(1 for pp in pays if pp["문제"])}


def run_analysis(date_from, date_to, base_url, conn, include_set=None,
                 surgery_free=None, dreamlens_set=None):
    """
    엔진을 호출해 대사 실행(기간). 반환: (result, exam_rows, billing_items_rows)
    include_set: CRM 예약(F/D) (환자번호,날짜) 집합. 주어지면 그 집합만 남김.
    surgery_free: CRM 수술 프리 dict.
    dreamlens_set: 드림렌즈(D) (환자,날짜) → EMR차트누락에서 제외.
    """
    device_to_codes, code_set, free_codes, exclude_codes, exclude_devices = load_mapping()
    exam_rows = fetch_exam(date_from, date_to, base_url)
    billing_items_rows = fetch_billing_items(date_from, date_to, conn)
    crm_exclude = fetch_crm_exclusions(date_from, date_to, conn)
    chart_set = fetch_emr_charts(date_from, date_to, conn)   # EMR 차트(category_id=50)
    bad_main_dx = fetch_bad_main_dx(date_from, date_to, conn)  # 주상병 H3588/H4019
    dryeye_drugs = fetch_dryeye_drugs(conn)                    # 건조증 약 코드
    dryeye_alerts = fetch_dryeye_dx_alerts(date_from, date_to, conn, dryeye_drugs)
    ilban_visits = fetch_ilban_visits(date_from, date_to, conn)   # 일반(외래) 접수
    if ilban_visits:   # 일반[외래]는 상병 필수 아님 → 건조증 상병 체크 제외
        dryeye_alerts = [a for a in dryeye_alerts if (a[0], a[1]) not in ilban_visits]
    if DRYEYE_SKIP_SURGERY_FREE and surgery_free:   # 수술 후 프리 기간 제외(옵션)
        dryeye_alerts = [a for a in dryeye_alerts
                         if not _is_surgery_free(a[0], a[1], surgery_free)]
    chojae_alerts = fetch_chojae_alerts(date_from, date_to, conn)  # 초재진 오류

    # CRM 예약(F/D) 필터: 명단에 있는 (환자,날짜)만 남김
    if include_set is not None:
        def _keep_iri(r):
            return ((r.get("PATIENT_NO") or "").strip(),
                    (r.get("RECORD_BEGIN_DT") or "").strip()) in include_set
        def _keep_ocs(r):
            return ((r.get("patient_no") or "").strip(),
                    (r.get("visit_date") or "").strip()) in include_set
        exam_rows = [r for r in exam_rows if _keep_iri(r)]
        billing_items_rows = [r for r in billing_items_rows if _keep_ocs(r)]
        # EMR 차트도 F/D 명단만 남김 (수술 등 비외래 고객 차트 오탐 방지)
        chart_set = {t for t in chart_set if t in include_set}

    result = reconcile(exam_rows, billing_items_rows, device_to_codes, code_set,
                       free_codes, exclude_codes, crm_exclude, exclude_devices,
                       surgery_free, chart_set, dreamlens_set, bad_main_dx,
                       dryeye_alerts, chojae_alerts,
                       glaucoma_dx=fetch_glaucoma_dx(date_from, date_to, conn))
    if BASIC_EXAM_CHECK:   # 11/09 기본검사 3종 (CRM 외래·드림렌즈 보험 진료)
        gat, but = [], []
        charted = (fetch_gat_charted(date_from, date_to, conn)
                   if (GAT_SKIP_IF_CHARTED or GAT_UNBILLED_CHECK) else set())
        result["기본검사확인"] = fetch_basic_exam_alerts(date_from, date_to, conn,
                                                       billing_items_rows, include_set, gat_out=gat,
                                                       but_out=but,
                                                       gat_charted=charted if GAT_SKIP_IF_CHARTED else None)
        result["GAT차팅확인"] = gat
        result["BUT차팅확인"] = but
        if GAT_UNBILLED_CHECK:   # 12/04 닥터소견 GAT 있는데 K9004 없음
            result["GAT수납확인"] = find_gat_unbilled(charted, billing_items_rows)
    # 프리코드 목록(5번)
    free_list = build_free_list(date_from, date_to, billing_items_rows, surgery_free,
                                conn, include_set, free_codes, exclude_codes,
                                device_to_codes)
    result["_free_list"] = free_list
    return result, exam_rows, billing_items_rows
