# -*- coding: utf-8 -*-
r"""
마감검수 판정 규칙 회귀 테스트 (DB·검사기록 시스템 접속 없이 가상 데이터로 실행)
---------------------------------------------------------------
emr_core.py 를 고친 뒤 서버에 반영하기 전에 실행 → 기존 규칙이 깨지지 않았는지 확인.
지금까지 사용 부서와 확정한 규칙(2026-10-27 기준)을 사례로 고정해 둔 것.

실행: 서버 폴더에서  python tests_emr.py
      → 마지막 줄이 '전체 통과'면 반영해도 됨. 실패 항목이 있으면 반영 전에 확인.
규칙을 사용 부서와 새로 확정하면 여기에 사례를 하나씩 추가한다.
"""
from types import SimpleNamespace as N
import emr_core as c

D = "2026-09-22"
results = []


def check(name, cond):
    results.append((name, bool(cond)))


def dk(n):
    return c._canon_dev(n)


# ---------- 가상 매핑표 ----------
for n in ["3D OCT", "Cirrus OCT", "Pentacam HR", "Optomap", "AL-SCAN", "Slitlamp",
          "OPD-SCAN3", "Topo"]:
    c.DEVICE_DISPLAY[dk(n)] = n
D2C = {dk("3D OCT"): {"K9007", "EZ902", "E9002", "FREE82"},
       dk("Cirrus OCT"): {"K9007", "EZ902", "FREE82"},
       dk("Pentacam HR"): {"E9004X", "FREE84"},
       dk("Optomap"): {"E9003X"},
       dk("AL-SCAN"): {"E9007", "EZ903", "FREE97", "K9006"},
       dk("Slitlamp"): {"E9001", "FREE81", "FREE83"},
       dk("OPD-SCAN3"): {"FREE99"},
       dk("Topo"): {"EZ901"}}
CODES = set().union(*D2C.values()) | {"E9006", "E9006-1"}
FREE = {"FREE82", "FREE84", "FREE97", "FREE99", "FREE81", "FREE83"}


def I(p, dev):
    return {"PATIENT_NO": p, "RECORD_BEGIN_DT": D, "CHECKUP_KIND_NM": dev}


def O(p, code, t="0"):
    return {"patient_no": p, "visit_date": D, "billing_code": code, "type_no": t}


def cats(r, p):
    """환자 p 의 (분류, 장비/코드) 목록."""
    return {(k, str(t[2])) for k, rows in r.items() if not k.startswith("_")
            for t in rows if str(t[0]) == p}


def has(r, p, cat, dev=None):
    return any(k == cat and (dev is None or dev in d) for k, d in cats(r, p))


# ---------- 1. OCT ----------
iri = [I("A", "D OCT"), I("A", "Optomap"),            # OCT+Optomap, E9003+EZ902
       I("B", "DRI OCT"),                              # K9007 만 (드림렌즈 9월 사례)
       I("C", "Cirrus OCT"),                           # EZ902 만 (시야 동반 9월 사례)
       I("E", "D OCT"),                                # 아무 OCT 코드 없음 → 누락
       I("F", "D OCT"), I("F", "AL-SCAN"),             # OCT 코드 없음 + 다른 무료 → 무료추정
       I("G", "D OCT"), I("G", "Pentacam"),            # OCT 수납 + Pentacam FREE → 정상(10/26 버그)
       I("H", "D OCT")]                                # FREE82 → 무료
ocs = [O("A", "E9003"), O("A", "EZ902", "1"), O("B", "K9007"), O("C", "EZ902", "1"),
       O("F", "FREE97", "1"), O("G", "K9007"), O("G", "EZ902", "1"), O("G", "FREE84", "1"),
       O("H", "FREE82", "1")]
r = c.reconcile(iri, ocs, D2C, CODES, FREE)
check("OCT+Optomap 검사 있음 E9003+EZ902 (K9007 없음) → 정상 (10/30 보정)",
      has(r, "A", "정상", "OCT") and not has(r, "A", "옵토맵확인"))
check("OCT+Optomap → Optomap 따로 수납누락 안 뜸", not has(r, "A", "수납누락"))
check("OCT K9007 단독 → 수납누락(EZ902) (10/30)", has(r, "B", "수납누락", "OCT"))
check("Cirrus EZ902 단독(한 가지 검사) → 정상 (11/02)", has(r, "C", "정상", "Cirrus") and not has(r, "C", "옵토맵확인"))
check("OCT 코드 전혀 없음 → 수납누락", has(r, "E", "수납누락", "OCT"))
check("OCT 코드 없음 + 그날 무료 → 무료추정", has(r, "F", "무료검사", "OCT"))
check("OCT 수납 + Pentacam FREE → OCT 정상, 검사기록없음 없음",
      has(r, "G", "정상", "OCT") and not has(r, "G", "검사기록없음"))
check("OCT FREE82 → 무료검사", has(r, "H", "무료검사", "OCT"))

# ---------- 2. 약물치료확인 ----------
iri = [I("P", "Pentacam")]
ocs = [O("P", "EZ901")]
r = c.reconcile(iri, ocs, {**D2C, dk("Topo"): set()}, CODES - {"EZ901"}, FREE)  # EZ901 매핑 없어도
check("Pentacam + EZ901 → 약물치료확인 (매핑표에 EZ901 없어도)", has(r, "P", "약물치료확인"))
check("약물치료확인 건은 Pentacam 수납누락 중복 표시 없음", not has(r, "P", "수납누락"))

# ---------- 3. 장비별 예외 ----------
iri = [I("S", "Slitlamp"),
       I("L", "AL-SCAN"), I("L", "Topo"),              # 같은 날 EZ901 → AL-SCAN 수납 없음 정상
       I("M", "AL-SCAN"),                              # 드림렌즈 아님·EZ901 없음 → 누락
       I("Q", "OPD scan3")]                            # 무료 전용 장비
ocs = [O("L", "EZ901")]
r = c.reconcile(iri, ocs, D2C, CODES, FREE)
check("Slitlamp 미수납 → 수납누락 (10/30 기본 E9001)", has(r, "S", "수납누락", "Slitlamp"))
check("AL-SCAN FREE97 없음 → 수납누락 (10/30 기본 FREE97)", has(r, "L", "수납누락", "AL-SCAN"))
check("AL-SCAN 단독 미수납 → 수납누락", has(r, "M", "수납누락", "AL-SCAN"))
check("무료 전용 장비(OPD-SCAN3) 미수납 → 무료", has(r, "Q", "무료검사"))
r = c.reconcile([I("N", "AL-SCAN"), I("N2", "AL-SCAN"), I("N3", "AL-SCAN"), I("S2", "Slitlamp")],
                [O("N2", "FREE97", "1"), O("N3", "K9006"), O("S2", "E9001")], D2C, CODES, FREE)
check("AL-SCAN FREE97 → 무료검사(정상) (10/30)", has(r, "N2", "무료검사", "AL-SCAN"))
check("AL-SCAN K9006 → 드림렌즈신규확인 (10/30)",
      has(r, "N3", "드림렌즈신규확인") and not has(r, "N3", "수납누락"))
check("Slitlamp E9001 → 정상", has(r, "S2", "정상", "Slitlamp"))

# ---------- 4. K5M ----------
iri = [I("K1", "K5M"), I("K2", "K5M"), I("K2", "K5M"), I("K3", "K5M")]
ocs = [O("K1", "E9006"), O("K1", "E9006-1"), O("K1", "E9001"),
       O("K2", "E9006"), O("K2", "E9001")]
r = c.reconcile(iri, ocs, D2C, CODES, FREE)
check("K5M E9006·E9006-1 + E9001 → 정상 + MEIBO확인 (10/30)",
      has(r, "K1", "정상", "K5M") and has(r, "K1", "MEIBO확인") and not has(r, "K1", "초과청구"))
check("K5M 2건 + E9006·E9001 → 정상 (11/02 검사 수 기준)", has(r, "K2", "정상", "K5M"))
r2 = c.reconcile([I("K8", "K5M"), I("K8", "K5M")], [O("K8", "E9006")], D2C, CODES, FREE)
check("K5M 2건인데 E9006만 → 수납누락(검사 2건·수납 1건) (11/02)", has(r2, "K8", "수납누락", "K5M"))
check("K5M E9006 없음 → 수납누락", has(r, "K3", "수납누락", "K5M"))
r = c.reconcile([I("K4", "K5M"), I("K4", "Slitlamp")],
                [O("K4", "E9006"), O("K4", "E9006-1"), O("K4", "E9001")], D2C, CODES, FREE)
check("K5M + 같은 날 Slitlamp E9001 → MEIBO확인 아님(Slitlamp 수납)", not has(r, "K4", "MEIBO확인"))
r = c.reconcile([I("G1", "D OCT")], [O("G1", "K9007"), O("G1", "EZ902", "1"), O("G1", "E9002")],
                D2C, CODES, FREE)
check("OCT K9007+EZ902 + E9002, 녹내장 상병 없음 → 정상 + 망막급여확인 (10/30)",
      has(r, "G1", "정상", "OCT") and has(r, "G1", "망막급여확인"))
r = c.reconcile([I("G1", "D OCT")], [O("G1", "K9007"), O("G1", "EZ902", "1"), O("G1", "E9002")],
                D2C, CODES, FREE, glaucoma_dx={("G1", D)})
check("OCT + E9002 + 녹내장 상병(H40·H42) → 망막급여확인 아님 (10/30 보정)", not has(r, "G1", "망막급여확인"))

# K5M·OCT 11/02 확정 사례
r = c.reconcile([I("K6", "K5M"), I("K7", "K5M"), I("K7", "K5M"), I("DR", "D OCT"), I("OB", "D OCT")],
                [O("K6", "E9006"), O("K7", "E9006"), O("K7", "E9001"), O("DR", "K9007"), O("OB", "K9007")],
                D2C, CODES, FREE, dreamlens_set={("DR", D)})
check("K5M 1건(BUT만) E9006 → 정상 (11/02)", has(r, "K6", "정상", "K5M") and not has(r, "K6", "수납누락"))
check("K5M 2건 E9006+E9001(BUT+MEIBO) → 정상 + MEIBO확인", has(r, "K7", "정상", "K5M") and has(r, "K7", "MEIBO확인"))
check("드림렌즈 OCT K9007 단독 → 정상 (11/02)", has(r, "DR", "정상", "OCT"))
check("드림렌즈 아닌 OCT K9007 단독 → 수납누락(EZ902)", has(r, "OB", "수납누락", "OCT"))

# ---------- 5. 검사기록없음 ----------
ocs = [O("X", "E9006"), O("Y", "FREE97", "1"), O("Z", "K9007")]
r = c.reconcile([], ocs, D2C, CODES, FREE)
check("E9006 단독 수납 → 검사기록없음 아님", not has(r, "X", "검사기록없음"))
check("무료코드 단독 → 검사기록없음 아님", not has(r, "Y", "검사기록없음"))
check("유료 검사코드 단독(K9007) → 검사기록없음", has(r, "Z", "검사기록없음"))

# ---------- 6. 프리코드 목록 (기본세팅 FREE 5개만 제외) ----------
fl = c.build_free_list(D, D, [O("A", "FREE84", "1"), O("A", "FREE94", "1"), O("B", "FREE83", "1"),
                              O("C", "K9007", "2"), O("D", "FREE97", "1"), O("E", "FREE82", "1")],
                       {}, None, None, {"FREE83", "FREE82"}, {}, D2C)
codes = {cd for row in fl for cd in row[5]}
check("프리코드: 기본세팅 FREE84·FREE97 제외", "FREE84" not in codes and "FREE97" not in codes)
check("프리코드: FREE94·FREE83·FREE82·Free 받은 K9007 표시",
      {"FREE94", "FREE83", "FREE82", "K9007"} <= codes)


# ---------- 7. 초재진 ----------
class Cur:
    def __init__(self, data):
        self.data = data

    def execute(self, q, params):
        self.q, self.p = q, params

    def fetchall(self):
        if "IN (" in self.q:
            pn, to = set(self.p[:-1]), self.p[-1]
            rows = [x for x in self.data if x[0] in pn and x[1] <= to]
        else:
            f, t = self.p
            rows = [x for x in self.data if f <= x[1] <= t]
        return [N(pno=a, d=b, fdrc=f, kind=k, tp=tp) for a, b, f, k, tp in rows]


class Conn:
    def __init__(self, data):
        self.data = data

    def cursor(self):
        return Cur(self.data)


HIST = [  # (차트, 날짜, 초재진, 보험유형, 접수구분)
    ("P1", "20260424", "F", "11", "M"), ("P1", "20260425", "D", "00", "O"),
    ("P1", "20260721", "D", "00", "F"), ("P1", "20260922", "F", "11", "F"),   # 9/22 사례: 보험 초진 정상
    ("P2", "20260915", "F", "00", "M"), ("P2", "20260916", "D", "00", "F"),
    ("P2", "20260922", "F", "00", "F"),                                       # 일반 재진이어야 (정탐)
    ("P3", "20260101", "F", "11", "F"), ("P3", "20260401", "R", "11", "F"),   # 3개월 이내 재진 정상
    ("P4", "20260101", "F", "11", "F"), ("P4", "20260402", "R", "11", "F"),   # +1일 → 초진이어야
    ("P5", "20260801", "F", "00", "F"), ("P5", "20260922", "R", "11", "F"),   # 일반 후 보험 → 보험 초진이어야 (10/27 확정)
    ("P6", "20260801", "F", "11", "M"), ("P6", "20260805", "D", "00", "O"),
    ("P6", "20260922", "F", "11", "F"),                                       # 검사CRM→수술→초진 (5-1 옵션 대상)
    ("P7", "20260801", "F", "11", "M"), ("P7", "20260922", "F", "11", "F"),   # 검사CRM→(수술 없음)→초진
    ("P8", "20260801", "F", "11", "M"), ("P8", "20260922", "R", "11", "F"),   # 검사CRM→(수술 없음)→재진
]
conn = Conn(HIST)
c.CHOJAE_SKIP_EXAM_CRM = False   # 10/27 확정값


def alerted(p, frm="2026-04-01", to=D):
    return any(a[0] == p for a in c.fetch_chojae_alerts(frm, to, conn))


check("초재진: 보험 초진 후 일반 산정안함만 → 보험 초진 정상", not alerted("P1", D))
check("초재진: 일반 초진 1주 뒤 일반 초진 → 오류(정탐 유지)", alerted("P2", D))
check("초재진: 01-01 → 04-01 재진 정상", not alerted("P3", "2026-04-01", "2026-04-01"))
check("초재진: 01-01 → 04-02 재진 입력 → 오류", alerted("P4", "2026-04-02", "2026-04-02"))
check("초재진: 일반 초진 후 3개월 내 보험 재진 입력 → 오류(보험 초진이어야)", alerted("P5", D))
check("초재진(10/27 확정): 검사CRM 보험 초진→3개월 안 보험 초진 입력 → 오류(보험 재진이어야)", alerted("P6", D))
c.CHOJAE_SKIP_EXAM_CRM, c.CHOJAE_SKIP_EXAM_CRM_MODE = True, "항상"
check("초재진 옵션(항상): 검사CRM→수술→초진 → 오류 없음", not alerted("P6", D))
check("초재진 옵션(항상): 검사CRM→재진 입력 → 오류(초진이어야)", alerted("P8", D))
c.CHOJAE_SKIP_EXAM_CRM_MODE = "수술시"
check("초재진 옵션(수술시): 검사CRM→수술→초진 → 오류 없음", not alerted("P6", D))
check("초재진 옵션(수술시): 검사CRM→수술 없음→초진 → 오류(재진이어야)", alerted("P7", D))
check("초재진 옵션(수술시): 검사CRM→수술 없음→재진 → 오류 없음", not alerted("P8", D))
c.CHOJAE_SKIP_EXAM_CRM, c.CHOJAE_SKIP_EXAM_CRM_MODE = False, "항상"

# ---------- 8. 일반 접수(건조증 제외 대상) ----------
iv = c.fetch_ilban_visits(D, D, Conn([("P2", "20260922", "F", "00", "F"),
                                      ("Q1", "20260922", "D", "00", "O"),
                                      ("Q2", "20260922", "D", "00", "F"),
                                      ("Q2", "20260922", "F", "11", "F")]))
check("일반 접수만 있는 날 → 건조증 제외 대상", ("Q1", D) in iv)
check("일반+보험 접수 같은 날 → 건조증 체크 유지", ("Q2", D) not in iv)

# ---------- 10. 금요일 회신 대비 스위치 (10/28) ----------
def run(iri, ocs, **kw):
    return c.reconcile(iri, ocs, D2C, CODES, FREE, **kw)

# 1) FREE84 + EZ901
iri = [I("P", "Pentacam"), I("Q", "Pentacam")]
ocs = [O("P", "EZ901"), O("Q", "EZ901"), O("Q", "FREE84", "1")]
c.DRUG_INCLUDE_FREE84 = True
r = run(iri, ocs)
check("스위치1 켬(이전): FREE84+EZ901 → 약물치료확인", has(r, "Q", "약물치료확인"))
c.DRUG_INCLUDE_FREE84 = False
r = run(iri, ocs)
check("10/30 확정: FREE84+EZ901 → Pentacam+Topo 정상, 검사기록없음 없음 / EZ901 단독은 약물치료확인 유지",
      not has(r, "Q", "약물치료확인") and has(r, "Q", "정상", "Topo")
      and not has(r, "Q", "검사기록없음") and has(r, "P", "약물치료확인"))

# 3) 보험유형 21
conn21 = Conn([("V1", "20260801", "F", "11", "F"), ("V1", "20260922", "R", "21", "F")])
c.INS_GROUP_MODE = "묶음"
check("스위치3 기본(묶음): 건강보험 초진 → 의료급여 재진 정상",
      not any(a[0] == "V1" for a in c.fetch_chojae_alerts(D, D, conn21)))
c.INS_GROUP_MODE = "유형별"
check("스위치3 유형별: 건강보험 초진 → 의료급여 재진 입력 → 오류",
      any(a[0] == "V1" for a in c.fetch_chojae_alerts(D, D, conn21)))
c.INS_GROUP_MODE = "묶음"

# 4) (참고) 10/30 이전 스위치 — 새 규칙을 잠시 끄고 확인
c.OCT_RULE_1030 = c.K5M_RULE_1030 = c.ALSCAN_RULE_1030 = False
iri = [I("B", "DRI OCT"), I("A", "D OCT"), I("A", "Optomap")]
ocs = [O("B", "K9007"), O("A", "E9003"), O("A", "EZ902", "1")]
c.OCT_ANY_CODE_OK = False
r = run(iri, ocs)
check("스위치4 OCT 원래규칙: K9007 단독 → 누락 EZ902", has(r, "B", "수납누락", "OCT"))
check("스위치4 OCT 원래규칙: Optomap 동시 E9003+EZ902 → 정상", has(r, "A", "정상", "OCT"))
c.OCT_ANY_CODE_OK = True

# 4) K5M 원래 규칙
iri = [I("K1", "K5M"), I("K2", "K5M"), I("K2", "K5M")]
ocs = [O("K1", "E9006"), O("K1", "E9006-1"), O("K2", "E9006")]
c.K5M_E9006_ONLY = False
r = run(iri, ocs)
check("스위치4 K5M 원래규칙: 1건에 E9006-1 → 초과청구", has(r, "K1", "초과청구"))
check("스위치4 K5M 원래규칙: 2건에 E9006만 → 누락 E9006-1", has(r, "K2", "수납누락", "K5M"))
c.K5M_E9006_ONLY = True

# 4) Slitlamp / AL-SCAN
c.SLITLAMP_OPTIONAL = False
r = run([I("S", "Slitlamp")], [])
check("스위치4 Slitlamp 필수: 미수납 → 수납누락", has(r, "S", "수납누락", "Slitlamp"))
c.SLITLAMP_OPTIONAL = True
c.ALSCAN_DREAMLENS_OK = False
r = run([I("N", "AL-SCAN")], [], dreamlens_set={("N", D)})
check("스위치4 AL-SCAN 필수: 드림렌즈 미수납 → 수납누락", has(r, "N", "수납누락", "AL-SCAN"))
c.OCT_RULE_1030 = c.K5M_RULE_1030 = c.ALSCAN_RULE_1030 = True
c.SLITLAMP_OPTIONAL = c.ALSCAN_DREAMLENS_OK = False

# ---------- 11. 건조증 11/09 확정 ----------
class DCur:
    def __init__(self): self.q = ""
    def execute(self, q, params=None): self.q = q
    def fetchall(self):
        if c.SCHEMA["billing_items"] in self.q:
            return [N(pno="B1", d=D, code="900000001", t="0"),   # 보험 처방, 상병 H0411+H101
                    N(pno="B2", d=D, code="900000001", t="1"),   # 비급여 처방, 상병 없음
                    N(pno="B3", d=D, code="900000001", t="0"),   # 보험 처방, H0411만
                    N(pno="B4", d=D, code="900000001", t="0")]   # 보험 처방, 상병 없음
        return [N(pno="B1", d=D, dx="H0411"), N(pno="B1", d=D, dx="H101"),
                N(pno="B3", d=D, dx="H0411")]
class DConn:
    def cursor(self): return DCur()
al = {a[0]: a[3] for a in c.fetch_dryeye_dx_alerts(D, D, DConn(), {"900000001"})}
check("건조증(11/09): H101+H0411 → 정상(H101이 H1618 대신)", "B1" not in al)
check("건조증(11/09): 인공눈물 비급여 처방 → 상병 체크 제외", "B2" not in al)
check("건조증: 보험 처방 H0411만 → 상병누락 H1618", al.get("B3") == "상병누락: H1618")
check("건조증: 보험 처방 상병 없음 → 상병누락 H1618, H0411", al.get("B4") == "상병누락: H1618, H0411")

# ---------- 12. 11/09 미매핑 확인 결과 규칙 ----------
c.DEVICE_DISPLAY[dk("OQAS")] = "OQAS"
D2C_O = {**D2C, dk("OQAS"): {"E9008", "FREE93"}}
r = c.reconcile([I("Q1", "OQAS"), I("Q2", "HD analyzer"), I("Q3", "OQAS")],
                [O("Q1", "FREE93", "1"), O("Q2", "E9008(비급여)", "1")], D2C_O, CODES | {"E9008", "FREE93"},
                FREE | {"FREE93"})
check("OQAS FREE93 → 무료검사(정상) (11/09)", has(r, "Q1", "무료검사", "OQAS"))
check("OQAS(HD analyzer) E9008 → 오카스수납확인 (11/09)",
      has(r, "Q2", "오카스수납확인") and not has(r, "Q2", "수납누락") and not has(r, "Q2", "검사기록없음"))
check("OQAS 수납 없음 → 수납누락(FREE93)", has(r, "Q3", "수납누락", "OQAS"))
bconn = Conn([("V1", "20260922", "R", "11", "F"), ("V2", "20260922", "R", "11", "F"),
              ("V3", "20260922", "D", "11", "F"), ("V4", "20260922", "F", "00", "F")])
bo = [O("V1", "K9002"), O("V1", "K9001"), O("V1", "K9003"), O("V2", "K9002"), O("V2", "K9001")]
ba = {a[0]: a[3] for a in c.fetch_basic_exam_alerts(D, D, bconn, bo)}
check("기본검사: 보험 진료 3종 다 있음 → 정상", "V1" not in ba)
check("기본검사: 보험 진료 K9003 없음 → 기본검사확인 (11/09)", ba.get("V2") == "누락: K9003")
check("기본검사: 산정안함·일반 접수는 무시", "V3" not in ba and "V4" not in ba)
dconn = Conn([("V5", "20260922", "R", "11", "D"), ("V6", "20260922", "R", "11", "D")])
da = {a[0]: a[3] for a in c.fetch_basic_exam_alerts(D, D, dconn,
        [O("V5", "K9002"), O("V5", "K9001"), O("V6", "K9002")])}
check("기본검사(11/11): 드림렌즈 접수는 K9003 없어도 정상", "V5" not in da)
check("기본검사(11/11): 드림렌즈도 K9001 없으면 기본검사확인", da.get("V6") == "누락: K9001")
gconn = Conn([("G1", "20260922", "R", "11", "F"), ("G2", "20260922", "R", "11", "F"),
              ("G3", "20260922", "R", "11", "M")])
gat = []
ga = {a[0]: a[3] for a in c.fetch_basic_exam_alerts(D, D, gconn,
        [O("G1", "K9002"), O("G1", "K9001"), O("G1", "K9004"),
         O("G2", "K9002"), O("G2", "K9004")], gat_out=gat)}
check("기본검사(11/16): K9003 대신 K9004(GAT) → 기본검사확인 아님 + GAT차팅확인",
      "G1" not in ga and any(g[0] == "G1" for g in gat))
check("기본검사(11/16): K9004 있어도 K9001 없으면 K9001만 누락", ga.get("G2") == "누락: K9001")
gat2 = []
c.fetch_basic_exam_alerts(D, D, gconn,
        [O("G1", "K9002"), O("G1", "K9001"), O("G1", "K9004"),
         O("G2", "K9002"), O("G2", "K9004")], gat_out=gat2,
        gat_charted={("G1", "2026-09-22")})
check("GAT(12/04): 닥터소견에 GAT 차팅 있으면 GAT차팅확인 제외, 없으면 표시",
      not any(g[0] == "G1" for g in gat2) and any(g[0] == "G2" for g in gat2))
un = c.find_gat_unbilled({("U1", D), ("U2", D), ("U3", D)},
        [O("U1", "K9004"), O("U1", "K9002"), O("U2", "K9002"), O("U2", "K9001")])
check("GAT(12/04): 소견에 GAT 있는데 K9004 없음 → GAT수납확인, 처방 없는 날·K9004 있는 날은 제외",
      [u[0] for u in un] == ["U2"])
un2 = c.find_gat_unbilled({("V1", D), ("V2", D), ("V3", D)},
        [O("V1", "E9005"), O("V1", "K9002"), O("V2", "FREE90"), O("V2", "FREE900"), O("V3", "K9003")])
check("GAT(12/04 회신): E9005 직접 수납·Free 고객 FREE90은 정상, K9003로 받으면 GAT수납확인",
      [u[0] for u in un2] == ["V3"])
eb = {a[0]: a[3] for a in c.fetch_basic_exam_alerts(D, D, Conn([("W1", "20260922", "R", "11", "F")]),
        [O("W1", "K9002"), O("W1", "K9001"), O("W1", "E9005")])}
check("기본검사(12/04 회신): E9005 직접 수납이면 K9003 누락 아님", "W1" not in eb)
check("GAT(12/04): 소견 표기 'GAT: 13/14'는 인정, 'GATE'는 아님",
      bool(c.GAT_NOTE_RE.search("OCT,FP,VF ... GAT: 13/14 [AL-SCAN]")) and not c.GAT_NOTE_RE.search("GATE"))
check("기본검사(11/16): 검사CRM 접수는 제외", "G3" not in ga)
mconn = Conn([("M1", "20260922", "R", "11", "F"), ("M2", "20260922", "R", "11", "F"),
              ("M3", "20260922", "R", "11", "F")])
ma = {a[0]: a[3] for a in c.fetch_basic_exam_alerts(D, D, mconn,
        [O("M1", "MZ901-OL3"), O("M1", "K9002"), O("M2", "MZ901"), O("M3", "MZ901-OL")])}
check("기본검사(11/16): MZ901 계열 + K9002만 → 정상", "M1" not in ma)
check("기본검사(11/16): MZ901 계열인데 K9002도 없으면 K9002만 누락",
      ma.get("M2") == "누락: K9002" and ma.get("M3") == "누락: K9002")
fconn = Conn([("F1", "20260922", "R", "11", "F"), ("F2", "20260922", "R", "11", "F"),
              ("F3", "20260922", "R", "11", "F")])
but = []
fa = {a[0]: a[3] for a in c.fetch_basic_exam_alerts(D, D, fconn,
        [O("F1", "FREE900"), O("F1", "FREE92"), O("F1", "FREE90"),
         O("F2", "EY901"), O("F2", "K9001"), O("F2", "K9003"),
         O("F3", "K9005")], but_out=but)}
check("기본검사(11/16): FREE900·FREE92·FREE90 → 세극등·ARK·안압 수납으로 인정", "F1" not in fa)
_cb = c.build_confirm_by_patient({"수납누락": [("R1", "2026-11-16", "Pentacam", None)]})
check("화면(11/19): 일반 장비 수납누락 대표 문제 '-' 대신 '장비 — 수납 없음'",
      _cb and _cb[0][2] == "Pentacam — 수납 없음")
nconn = Conn([("N1", "20260922", "R", "11", "F")])
check("기본검사(11/16): 그날 처방 0건(예약 취소·미내원) → 제외",
      not c.fetch_basic_exam_alerts(D, D, nconn, []))
check("기본검사(11/16): K9002 대신 EY901 → 기본검사확인 아님 + BUT차팅확인",
      "F2" not in fa and any(b[0] == "F2" and "EY901" in b[2] for b in but))
check("기본검사(11/16): K9005만 있고 ARK·안압 없음 → BUT차팅확인 + K9001·K9003 누락",
      fa.get("F3") == "누락: K9001, K9003" and any(b[0] == "F3" for b in but))

# ---------- 9. 확정 옵션 값 ----------
import importlib
_fresh = importlib.reload(c)
check("확정값: 초재진 검사CRM 제외 옵션 꺼짐", _fresh.CHOJAE_SKIP_EXAM_CRM is False)
check("확정값: 건조증 수술 후 제외 옵션 켜짐", _fresh.DRYEYE_SKIP_SURGERY_FREE is True)
check("확정값(10/30): FREE84+EZ901 제외·Slitlamp 필수·OCT/K5M/AL-SCAN 새 규칙",
      (not _fresh.DRUG_INCLUDE_FREE84) and (not _fresh.SLITLAMP_OPTIONAL)
      and (not _fresh.ALSCAN_DREAMLENS_OK) and _fresh.OCT_RULE_1030
      and _fresh.K5M_RULE_1030 and _fresh.ALSCAN_RULE_1030)
check("확정값(11/02): 보험유형 21·31(의료급여) = 보험 짝꿍", _fresh.INS_GROUP_MODE == "묶음")
check("확정값(11/16): 기본검사확인 켜짐(GAT·BUT 분리, 검사CRM 제외), 드림렌즈 안압 예외 켜짐",
      _fresh.BASIC_EXAM_CHECK is True and _fresh.BASIC_EXAM_DREAMLENS_SKIP_IOP is True
      and _fresh.BASIC_EXAM_SKIP_EXAM_CRM is True)
check("확정값(12/04): GAT 차팅(닥터소견) 있으면 GAT차팅확인 제외", _fresh.GAT_SKIP_IF_CHARTED is True)
check("확정값(12/04): GAT수납확인 켜짐", _fresh.GAT_UNBILLED_CHECK is True)

# ---------- 결과 ----------
fail = [n for n, ok in results if not ok]
for n, ok in results:
    print(("  OK  " if ok else "  실패 ") + n)
print()
print(f"전체 통과 ({len(results)}건)" if not fail else f"실패 {len(fail)}건 / 전체 {len(results)}건")
