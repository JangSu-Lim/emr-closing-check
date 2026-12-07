# emr-closing-check — EMR 마감검수 자동화

검사 장비 기록(검사기록 시스템)과 EMR 수납 기록을 **환자·날짜·장비/수납코드** 기준으로 대사해서,
하루 마감 때 확인해야 할 입력 오류(수납누락·검사기록없음·상병 누락·초재진 오류 등)를 한 화면에 모아 보여주는 프로그램입니다.

![예시 화면 (가짜 데이터)](docs/example_confirm_list.png)

> 이 저장소의 **수납코드는 모두 가짜 코드**입니다(`K9007`, `EZ902`, `FREE97` 등). 실제 운영 코드는 매핑표와 `emr_core.py` 상단 설정에서 바꿔 씁니다.
> 상병 코드(`H1618`, `H0411`, `H40`·`H42` 등)는 공개 표준 분류인 한국표준질병·사인분류(KCD) 코드입니다.

## 구조

```
[사용자 PC] emr_client (PySide6 화면) ──HTTP + 토큰──▶ [서버 PC] emr_server.py (Flask, :8500)
  화면만 있음, DB 접속정보 없음         ◀── JSON ───   emr_core.py(판정 엔진) · 매핑표 · .env
                                                            ↓
                                          EMR DB(MSSQL) / CRM DB(MSSQL) / 검사기록 시스템 API
```

- DB 접속정보·판정 로직·매핑표는 **서버 PC에만** 있습니다. 클라이언트는 결과 표만 받아 보여줍니다.
- 서버는 요청마다 토큰(`X-Auth-Token` 헤더)을 확인하고 접근 로그(`server_access.log`)를 남깁니다.

## 파일

| 파일 | 역할 |
|---|---|
| `emr_core.py` | 판정 엔진(대사 규칙 전부)과 화면용 데이터 가공. 규칙 스위치는 파일 상단에 모여 있음 |
| `emr_server.py` | Flask 중간 서버 (`/ping` 연결 확인, `/analyze` 기간 판정, `/detail` 환자·날짜 원자료, `/info_patients` 미매핑 건 환자 목록) |
| `emr_client.py` | 사용자용 화면 소스 (PySide6, Nuitka로 exe 빌드) |
| `tests_emr.py` | 판정 규칙 회귀 테스트 — DB 없이 가상 데이터로 실행 |
| `exam_emr_mapping.example.csv` | 장비 ↔ 수납코드 매핑표 예시(가짜 코드) |
| `.env.example` | 서버 접속정보 예시(자리표시자) |
| `schema_map.example.json` | DB 테이블·컬럼 이름 매핑 예시(일반 이름 기본값) |
| `start_server.bat` | 서버 실행 |
| `build_client.bat` | 클라이언트 exe 빌드 (Nuitka) |
| `deploy.bat` / `deploy.py` | 빌드한 exe와 매핑표를 공유폴더에 복사하고 버전 번호를 올림. 빌드가 소스보다 오래됐으면 중단 |
| `check_missing.py` | 확인 필요 건을 원자료(그날 검사·수납·앞뒤 7일 수납·예약·접수 이력)와 함께 엑셀로 진단 |
| `check_unmapped.py` | 매핑표에 없는 수납코드·장비 목록 엑셀(환자 정보 없음) — 사용 부서 확인 요청용 |
| `check_monthly.py` | 월별 입력 오류·확인 항목 추이(건수만) |
| `compare_versions.py` | 백업해 둔 예전 `emr_core.py`와 현재 버전의 판정 결과 비교 엑셀 |
| `simulate_options.py` | 규칙 스위치를 바꾸면 사라지는/생기는 건을 미리 보는 엑셀 (서버 설정은 바꾸지 않음) |
| `organize_results.py` | 서버 폴더 정리 — 결과 엑셀은 `결과\`, 날짜 백업은 `_백업\`로 옮기기만 함 |
| `docs/example_confirm_list.png` | 가짜 데이터로 그린 예시 화면 |

## 실행 방법

### 1. 서버 PC

```bat
pip install flask pyodbc requests openpyxl
copy .env.example .env                                   :: 값 채우기
copy exam_emr_mapping.example.csv exam_emr_mapping.csv   :: 실제 코드로 작성
copy schema_map.example.json schema_map.json             :: 실제 DB 구조에 맞춰 이름 매핑
python tests_emr.py                                      :: 마지막 줄 '전체 통과' 확인
start_server.bat
```

- `emr_server.py`의 `API_TOKEN`을 정해서 넣습니다(클라이언트와 같은 값).
- 매핑표와 `.env`는 `emr_core.py`의 `SHARED_DIR`(공유폴더) → 프로그램 폴더 순으로 찾습니다. 공유폴더를 쓰지 않으면 `SHARED_DIR`은 그대로 둬도 됩니다.

### 2. 클라이언트

```bat
pip install PySide6 openpyxl nuitka
```

1. `emr_client.py`의 `SERVER_URL`(서버 PC 주소)과 `API_TOKEN`(서버와 같은 값)을 채웁니다.
2. `build_client.bat` → `build_client\emr_client.exe` 생성
3. `deploy.py`의 `SHARED`(배포할 공유폴더)를 채운 뒤 `deploy.bat`

### 3. 코드 수정 반영 순서

1. 수정 전 파일을 백업 폴더에 복사
2. `python tests_emr.py` 전체 통과 확인
3. `__pycache__` 삭제 → 서버 재시작 (빠뜨리면 예전 코드가 계속 돕니다)
4. 화면을 바꿨다면 다시 빌드하고, 배포 후 실제 화면에서 확인

## 설정 (`.env`)

| 키 | 설명 |
|---|---|
| `DB_DRIVER`, `DB_SERVER`, `DB_DATABASE`, `DB_UID`, `DB_PWD`, `DB_ENCRYPT` | EMR DB(MSSQL) 접속 |
| `CRM_DRIVER`, `CRM_SERVER`, `CRM_DATABASE`, `CRM_UID`, `CRM_PWD`, `CRM_ENCRYPT` | 예약 필터용 CRM DB. `CRM_SERVER`를 비우면 예약 필터 없이 동작 |
| `EXAM_BASE_URL` | 검사기록 시스템 API 주소. 목록 경로는 `emr_core.fetch_exam()`의 `REPLACE_WITH_EXAM_LIST_PATH`를 실제 경로로 바꿉니다 |

## 매핑표 형식 (`exam_emr_mapping.csv`)

UTF-8 CSV, 한 줄 = 장비 하나와 수납코드 하나의 짝입니다. 예시는 `exam_emr_mapping.example.csv`.

| 열 | 필수 | 설명 |
|---|---|---|
| `exam_device` | ○ | 검사기록 시스템의 장비 이름. 대소문자·공백·하이픈 차이는 무시하고, 표기가 다르면 `emr_core.DEVICE_ALIAS`에 별칭을 추가. 장비와 무관한 코드는 `해당없음` |
| `billing_code` | ○ | EMR 수납(처방) 코드. 비워 두고 `exclude_flag=Y`이면 "수납코드 없는 장비"로 제외 |
| `billing_name` | ○ | 코드 이름(화면·엑셀 표시용) |
| `fee_type` |  | `무료`이면 무료 코드로 취급(수납이 없어도 무료검사) |
| `exclude_flag` |  | `Y`이면 대사에서 제외 |
| `exclude_reason` |  | 제외 사유(결과에 표시) |

`FREE`로 시작하는 코드는 매핑표와 관계없이 무료 코드로 봅니다.

## 판정 분류

| 묶음 | 분류 |
|---|---|
| 입력 오류 | 수납누락, 초과청구, 검사기록없음, EMR차트누락, 주상병오류, 건조증상병누락, 초재진오류 |
| 확인 항목 (이름이 '…확인') | 기본검사확인, 약물치료확인, 옵토맵확인, 망막급여확인, MEIBO확인, 드림렌즈신규확인, 오카스수납확인, GAT차팅확인, BUT차팅확인, GAT수납확인 |
| 참고 | 정보없음(검사측: 매핑표에 없는 장비 / 수납측: 매핑표에 없는 코드) |
| 정상·제외 | 정상, 무료검사, 수술프리(수술 후 무료 기간), 제외대상, 제외(검사CRM), 제외(수납코드 미입력 장비) |

클라이언트는 이름이 '확인'으로 끝나는 분류를 자동으로 '확인 항목'으로 보여 주므로, 서버에 새 확인 분류를 추가해도 화면을 다시 배포할 필요가 없습니다.

## 주요 판정 규칙 (예시 코드 기준)

| 항목 | 규칙 |
|---|---|
| 대사 대상 | CRM 예약이 외래·드림렌즈인 (환자, 날짜)만. 검사 상담(검사CRM) 접수의 검사는 제외 |
| 무료 | 유형번호 2(Free), `FREE~` 코드, 매핑표 무료코드 |
| OCT | 기본 `K9007`+`EZ902`. `EZ902`가 없으면 수납누락(드림렌즈 방문은 `K9007`만으로 정상). `K9007`이 없으면 옵토맵확인(그날 Optomap 기록이 있으면 정상). `E9002`가 있고 녹내장 상병이 없으면 망막급여확인 |
| K5M | 검사 기록 수만큼 수납(`E9006` 필수, `E9006-1`, `E9001`). `E9001`이 있으면 MEIBO확인(같은 날 Slitlamp 검사가 있으면 제외) |
| Slitlamp | 기본 `E9001`. 없으면 수납누락 |
| AL-SCAN | 기본 `FREE97`. `K9006`이면 드림렌즈신규확인 |
| OQAS | 기본 `FREE93`. `E9008`이면 오카스수납확인 |
| Pentacam | `FREE84`+`EZ901` = 정상. `EZ901`만 있으면 약물치료확인 |
| 초재진 | 같은 보험 구분끼리만 비교(일반↔일반, 보험↔보험). 산정안함은 제외. 직전 방문 후 달력 3개월 이내면 재진 |
| 주상병 | 첫 번째 상병이 지정 코드(`BAD_MAIN_DX`)면 오류 |
| 건조증 | 인공눈물(지정 약속 코드)을 보험으로 처방하면 `H1618`·`H0411` 필요. 수술 후 기간·일반 접수·비급여 처방은 제외 |
| 기본검사 | 보험 진료는 `K9002`·`K9001`·`K9003` 필요. 없으면 기본검사확인. `K9004`로 받으면 GAT차팅확인, `EY901`·`K9005`로 받으면 BUT차팅확인 |
| 수술 프리 | 수술 후 정해진 기간에는 수납이 없어도 수술프리 |

규칙별 켜고 끄는 스위치(`OCT_RULE_1030`, `BASIC_EXAM_CHECK`, `DRYEYE_SKIP_SURGERY_FREE` 등)는 `emr_core.py` 상단에 설명과 함께 있습니다.
스위치를 바꾸기 전에 `simulate_options.py`로 영향을 미리 보고, 바꾼 뒤에는 `tests_emr.py`를 돌립니다.

## 개인정보 주의

- `check_missing.py`, `compare_versions.py`, `simulate_options.py`의 결과 엑셀에는 차트번호가 들어갑니다. 서버 PC 밖으로 반출하지 마세요.
- `check_unmapped.py`, `check_monthly.py` 결과에는 환자 정보가 없습니다.
- `.env`, 실제 매핑표, 결과 엑셀은 `.gitignore`에 포함돼 있습니다.

## DB 구조 매핑 (사용하는 EMR 구조에 맞추기)

SQL은 실제 테이블·컬럼 이름 대신 `<<논리이름>>` 토큰으로 적혀 있고, 실행 직전에 `emr_core.SCHEMA`의 값으로 바뀝니다.
공개본의 기본값은 아래 일반 이름이므로, 실제 EMR·CRM에 연결하려면 이름을 매핑해야 합니다.

1. `schema_map.example.json`을 `schema_map.json`으로 복사합니다.
2. 바꿀 키의 값만 실제 이름으로 고칩니다. 고치지 않을 키는 지워도 됩니다(기본값 사용).
   ```json
   {
     "billing_items": "MY_BILLING_TABLE",
     "billing_items.visit_date": "[진료 일자]",
     "visits.insurance_kind": "INS_KIND"
   }
   ```
   - 공백·한글·예약어 이름은 `[ ]`로 감쌉니다.
   - 키 이름을 잘못 쓰면 시작할 때 `알 수 없는 키` 오류로 멈춥니다(조용히 무시하지 않음).
3. 서버를 다시 시작합니다. `schema_map.json`은 공유폴더 → 프로그램 폴더 순으로 찾습니다.
4. `python tests_emr.py`로 판정 규칙이 그대로인지 확인합니다(테스트는 DB 없이 돌기 때문에 매핑과 무관하게 통과해야 합니다).

`schema_map.json`에는 실제 DB 구조가 들어가므로 `.gitignore`에 포함돼 있습니다.

| 논리 테이블 | 용도 | 논리 컬럼 (`테이블.컬럼` 키) |
|---|---|---|
| `billing_items` | 수납(처방) 내역 — 환자·진료일·처방코드·결제 유형 | `patient_no`, `visit_date`, `order_code`, `pay_type` |
| `visits` | 접수 내역 — 초재진·보험 구분·접수 종류 | `patient_no`, `visit_ymd`, `first_visit_flag`, `insurance_kind`, `visit_type`, `visit_subtype` |
| `diagnoses` | 상병 내역 — 상병코드·순번(0 = 주상병) | `patient_no`, `visit_date`, `dx_code`, `dx_seq` |
| `chart_images` | EMR 차트 문서 — 차트 작성 여부 확인용 | `patient_no`, `in_date`, `category_id` |
| `doctor_notes` | 의사 소견 — GAT 차팅 확인용 | `patient_no`, `visit_date`, `note_text`, `note_group` |
| `doctor_notes_extra` | 의사 소견(보조 테이블, 같은 컬럼 구조) | `(doctor_notes 와 같음)` |
| `order_sets` | 약속 처방 묶음 — 건조증 인공눈물 목록 | `item_code`, `item_name`, `group_code` |
| `payments` | 수납 할인 사유 | `patient_no`, `pay_date`, `discount_reason` |
| `reservations` | CRM 예약 — 외래·드림렌즈 필터, 수술 이력(별도 CRM DB) | `customer_no`, `reserve_date`, `reserve_type`, `reserve_kind`, `reserve_state`, `operation_right`, `operation_left` |

값의 의미(코드 값)도 EMR마다 다를 수 있습니다. 예를 들어 `visits.insurance_kind`의 `00`(일반)·`11`(보험), `visits.visit_type`의 `M`(검사 상담)·`D`(드림렌즈)·`O`(수술),
`diagnoses.dx_seq` 0 = 주상병, `chart_images.category_id`·`order_sets.group_code` 값 등은 `emr_core.py`의 SQL과 상단 설정에서 맞춥니다.


## 설계 노트

설계 판단(결정 / 대안 / 선택과 이유 / 트레이드오프 / 검증 / 처음엔 몰랐던 것)은 [docs/DESIGN_NOTES.md](docs/DESIGN_NOTES.md) 에 정리했다. 변경 이력은 [CHANGELOG.md](CHANGELOG.md).
