# -*- coding: utf-8 -*-
"""
EMR 마감검수 - 중간 서버 (서버 PC에서 실행)
---------------------------------------------------------------
사용 부서 PC(클라이언트)의 요청을 받아 대사를 수행하고 결과만 JSON으로 응답한다.
DB 접속정보·대사로직·매핑표는 전부 이 서버(=서버 PC)에만 있다.
클라이언트에는 로직/접속정보가 전혀 없어 역분석해도 볼 것이 없다.

실행:  python emr_server.py
필요:  pip install flask pyodbc requests
같은 폴더: emr_core.py, exam_emr_mapping.csv, .env
"""

import os
import json
import datetime
import threading
from flask import Flask, request, jsonify

import emr_core as core

# =====================================================================
# 설정
# =====================================================================
HOST = "0.0.0.0"          # 모든 인터페이스에서 수신 (사용 부서 PC가 접속 가능)
PORT = 8500
# 공유 비밀키: 클라이언트도 동일 값을 가져야 호출 가능(외부 차단용).
# 운영 시 이 값을 바꾸고 클라이언트에도 같은 값을 넣으세요.
API_TOKEN = "REPLACE_WITH_API_TOKEN"
LOG_FILE = "server_access.log"
_CACHE = {}               # {date: (result, iri, ocs)}  더블클릭 상세용 캐시
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 20

app = Flask(__name__)


# =====================================================================
# 공통 유틸
# =====================================================================
def _log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}\t{request.remote_addr}\t{msg}"
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    print(line)


def _check_token():
    """헤더 또는 쿼리의 토큰 확인. 틀리면 False."""
    tok = request.headers.get("X-Auth-Token") or request.args.get("token")
    return tok == API_TOKEN


def _db_conn():
    """서버 로컬 .env 로 EMR MSSQL 접속."""
    import pyodbc
    env = core._load_env()
    if not env:
        raise RuntimeError(".env 를 찾을 수 없습니다(서버 폴더).")
    conn_str = (
        f"DRIVER={{{env['DB_DRIVER']}}};"
        f"SERVER={env['DB_SERVER']};DATABASE={env['DB_DATABASE']};"
        f"UID={env['DB_UID']};PWD={env['DB_PWD']};"
        f"Encrypt={env.get('DB_ENCRYPT','no')}"
    )
    return pyodbc.connect(conn_str), env


def _crm_conn(env):
    """CRM 서버(reservations) 접속. .env 의 CRM_* 값 사용. 없으면 None."""
    import pyodbc
    if not env.get("CRM_SERVER"):
        return None
    conn_str = (
        f"DRIVER={{{env.get('CRM_DRIVER', env.get('DB_DRIVER'))}}};"
        f"SERVER={env['CRM_SERVER']};DATABASE={env['CRM_DATABASE']};"
        f"UID={env['CRM_UID']};PWD={env['CRM_PWD']};"
        f"Encrypt={env.get('CRM_ENCRYPT','no')}"
    )
    return pyodbc.connect(conn_str)


def _cache_put(date, payload):
    with _CACHE_LOCK:
        _CACHE[date] = payload
        if len(_CACHE) > _CACHE_MAX:
            # 가장 오래된 것 제거
            oldest = next(iter(_CACHE))
            _CACHE.pop(oldest, None)


# =====================================================================
# 엔드포인트
# =====================================================================
@app.route("/ping")
def ping():
    """연결 확인용."""
    return jsonify({"ok": True, "service": "emr-magam", "time": str(datetime.datetime.now())})


@app.route("/analyze")
def analyze():
    """
    df, dt (YYYY-MM-DD) 기간으로 대사 실행 → 화면용 표(JSON) 반환.
    """
    if not _check_token():
        _log("REJECT /analyze (bad token)")
        return jsonify({"error": "unauthorized"}), 401
    df = (request.args.get("df") or request.args.get("date") or "").strip()
    dt = (request.args.get("dt") or df).strip()
    if not df:
        return jsonify({"error": "df/dt required (YYYY-MM-DD)"}), 400

    try:
        conn, env = _db_conn()
        try:
            # CRM 예약(F/D) 명단 + 수술 프리 + 드림렌즈(D) 조회
            include_set = None
            surgery_free = None
            dreamlens_set = None
            crm = _crm_conn(env)
            if crm is not None:
                try:
                    include_set = core.fetch_crm_reservations(df, dt, crm)
                    surgery_free = core.fetch_surgery_free(df, dt, crm)
                    dreamlens_set = core.fetch_dreamlens(df, dt, crm)
                finally:
                    crm.close()
            result, iri, ocs = core.run_analysis(
                df, dt, env["EXAM_BASE_URL"], conn, include_set, surgery_free,
                dreamlens_set)
        finally:
            conn.close()
    except Exception as e:
        _log(f"ERROR /analyze {df}~{dt}: {e}")
        return jsonify({"error": str(e)}), 500

    cache_key = f"{df}~{dt}"
    _cache_put(cache_key, (result, iri, ocs))

    confirm = core.build_confirm_by_patient(result)
    info = core.build_info_by_device(result)
    ok = core.build_ok_by_patient(result)
    counts = core.summary_counts(result)
    free_list = result.get("_free_list", [])
    _log(f"OK /analyze {df}~{dt}  확인필요환자={len(confirm)}")
    return jsonify({
        "df": df, "dt": dt,
        "summary": counts,
        "confirm": confirm,   # [(차트번호,날짜,대표문제,문제유형,건수)]
        "info": info,         # [(장비/코드,구분,환자수,건수)]
        "ok": ok,             # [(차트번호,날짜,대표구분,항목요약,건수)]
        "free_list": free_list,  # [(차트,구분,진료날짜,수술날짜,할인사유,[코드])]
    })


@app.route("/detail")
def detail():
    """df,dt(기간, 캐시키) + pno,date(특정행) 로 환자 상세 반환."""
    if not _check_token():
        return jsonify({"error": "unauthorized"}), 401
    df = (request.args.get("df") or "").strip()
    dt = (request.args.get("dt") or df).strip()
    pno = (request.args.get("pno") or "").strip()
    date = (request.args.get("date") or "").strip()
    with _CACHE_LOCK:
        cached = _CACHE.get(f"{df}~{dt}")
    if not cached:
        return jsonify({"error": "대사 캐시 없음. 먼저 조회하세요."}), 404
    result, iri, ocs = cached
    d = core.patient_detail(pno, date, iri, ocs, result)
    _log(f"OK /detail {df}~{dt} {pno} {date}")
    return jsonify(d)


@app.route("/info_patients")
def info_patients():
    """참고 탭에서 장비/코드 더블클릭 → 대상 환자 목록."""
    if not _check_token():
        return jsonify({"error": "unauthorized"}), 401
    df = (request.args.get("df") or "").strip()
    dt = (request.args.get("dt") or df).strip()
    key = (request.args.get("key") or "").strip()
    catlabel = (request.args.get("cat") or "").strip()
    with _CACHE_LOCK:
        cached = _CACHE.get(f"{df}~{dt}")
    if not cached:
        return jsonify({"error": "cache miss"}), 404
    result, iri, ocs = cached
    pts = []
    for cat in core.GROUP_INFO:
        if core.LABELS.get(cat, cat) != catlabel:
            continue
        for tup in result.get(cat, []):
            p, dd, k, name = core._row_to_display(cat, tup)
            if k == key:
                pts.append({"pno": p, "date": dd})
    return jsonify({"key": key, "cat": catlabel, "patients": pts})


if __name__ == "__main__":
    print(f"EMR 마감검수 서버 시작 → http://{HOST}:{PORT}  (토큰 필요)")
    print("종료하려면 이 창에서 Ctrl+C")
    app.run(host=HOST, port=PORT, threaded=True)
