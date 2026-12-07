# -*- coding: utf-8 -*-
"""
EMR 마감검수 도구 (사용 부서용 클라이언트)
---------------------------------------------------------------
화면만 있는 프로그램. 대사·DB접속·매핑은 전혀 없고, 중간 서버에
날짜를 요청해 결과(JSON)만 받아 표시한다.
→ 이 exe 를 역분석해도 접속정보·로직이 없어 볼 것이 없다.

실행:  python emr_client.py
빌드:  build_client.bat (Nuitka)
의존:  pip install PySide6 requests
"""

import sys
import json
import urllib.parse
import urllib.request

from PySide6.QtCore import Qt, QDate, QThread, Signal
from PySide6.QtGui import QColor, QFont, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QDateEdit, QPushButton, QLabel, QTabWidget, QTableWidget,
    QTableWidgetItem, QDialog, QTextEdit, QMessageBox, QHeaderView,
    QFileDialog, QCheckBox, QComboBox,
)

# =====================================================================
# 서버 접속 설정 (서버 PC = 중간서버)
#   운영 시 SERVER_URL 을 서버 PC 고정 IP로, TOKEN 을 서버와 동일하게.
# =====================================================================
SERVER_URL = "http://REPLACE_WITH_SERVER_IP:8500"      # 서버 PC 고정 IP
API_TOKEN = "REPLACE_WITH_API_TOKEN"        # ← 서버와 동일 값
APP_VERSION = "1"                             # 배포 버전(공유폴더 version.txt 와 맞춤)


# '확인 항목' = 오류가 아니라 사용 부서가 한 번 확인하자고 한 분류
#  11/09: 이름이 '확인'으로 끝나는 분류는 모두 확인 항목으로 봄 → 서버에 새 확인 분류가 생겨도 화면 재배포 불필요
CHECK_TYPES = {"약물치료확인", "옵토맵확인", "망막급여확인", "MEIBO확인", "드림렌즈신규확인",
               "오카스수납확인", "기본검사확인", "GAT차팅확인", "BUT차팅확인", "GAT수납확인"}


def _is_check(t):
    return t in CHECK_TYPES or t.endswith("확인")


def _api_get(path, params):
    params = dict(params or {})
    params["token"] = API_TOKEN
    url = f"{SERVER_URL}{path}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"X-Auth-Token": API_TOKEN})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


# =====================================================================
# 한 번 클릭에 구간이 선택되는 날짜 입력칸
# =====================================================================
class ClickDateEdit(QDateEdit):
    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, lambda: self.setSelectedSection(self.currentSection()))
    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.setSelectedSection(self.currentSection())


class CopyableLabel(QLabel):
    def __init__(self, text, copy_value, parent=None):
        super().__init__(text, parent)
        self._copy = str(copy_value)
        self.setToolTip("클릭하면 차트번호가 복사됩니다")
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("color:#1565C0; text-decoration:underline;")
    def mousePressEvent(self, e):
        QApplication.clipboard().setText(self._copy)
        self._show_toast(f"복사되었습니다: {self._copy}")
    def _show_toast(self, msg):
        from PySide6.QtCore import QTimer
        win = self.window()
        toast = QLabel(msg, win)
        toast.setStyleSheet(
            "background:#323232; color:white; padding:8px 16px;"
            "border-radius:6px; font-size:12px; font-weight:bold;")
        toast.adjustSize()
        x = (win.width() - toast.width()) // 2
        y = int(win.height() * 0.15)
        toast.move(max(0, x), max(0, y))
        toast.show(); toast.raise_()
        QTimer.singleShot(1000, toast.deleteLater)


# =====================================================================
# 서버 요청 스레드 (UI 멈춤 방지)
# =====================================================================
class AnalyzeWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, df, dt):
        super().__init__()
        self.df = df
        self.dt = dt

    def run(self):
        try:
            data = _api_get("/analyze", {"df": self.df, "dt": self.dt})
            if "error" in data:
                raise RuntimeError(data["error"])
            self.done.emit(data)
        except Exception as e:
            self.failed.emit(str(e))


# =====================================================================
# 상세 팝업 (서버가 준 detail JSON 을 표시)
# =====================================================================
class DetailDialog(QDialog):
    def __init__(self, detail, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"환자 {detail['환자번호']} · {detail['날짜']} 상세")
        self.resize(560, 460)
        lay = QVBoxLayout(self)
        head_box = QHBoxLayout()
        pre = QLabel("■ 차트번호 ")
        f = QFont(); f.setPointSize(12); f.setBold(True); pre.setFont(f)
        self.no_label = CopyableLabel(detail['환자번호'], detail['환자번호']); self.no_label.setFont(f)
        post = QLabel(f"   ·   {detail['날짜']}"); post.setFont(f)
        hint = QLabel("  (차트번호 클릭 시 복사)"); hint.setStyleSheet("color:#888;")
        for wgt in (pre, self.no_label, post, hint): head_box.addWidget(wgt)
        head_box.addStretch()
        lay.addLayout(head_box)

        import html as _html
        def esc(s): return _html.escape(str(s))

        RED = "color:#B00020; font-weight:bold;"
        p = ["<div style='font-family:맑은 고딕; font-size:13px;'>"]
        p.append("<p><b>【검사기록 시스템 검사 내역】</b></p>")
        if detail["검사"]:
            for e in detail["검사"]:
                op = f"  (검사자: {esc(e['검사자'])})" if e.get("검사자") else ""
                mark = "  ◀ EMR 확인 필요" if e.get("문제") else ""
                style = RED if e.get("문제") else ""
                p.append(f"<p style='margin:2px 0 2px 12px; {style}'>• {esc(e['장비'])} &nbsp; 검사ID {esc(e['검사ID'])}{op}{mark}</p>")
        else:
            style = RED if detail.get("문제수납수") else ""
            p.append(f"<p style='margin:2px 0 2px 12px; {style}'>(검사 기록 없음)</p>")

        p.append("<p style='margin-top:10px;'><b>【EMR 수납 내역】</b></p>")
        if detail["수납"]:
            for pc in detail["수납"]:
                free = " <span style='color:#0a7d00;'>[무료]</span>" if pc["유형번호"] == "2" else ""
                mark = "  ◀ 검사기록 시스템 확인 필요" if pc.get("문제") else ""
                style = RED if pc.get("문제") else ""
                p.append(f"<p style='margin:2px 0 2px 12px; {style}'>• {esc(pc['수납코드'])} &nbsp; {esc(pc['명칭'])}{free}{mark}</p>")
        else:
            style = RED if detail.get("문제검사수") else ""
            p.append(f"<p style='margin:2px 0 2px 12px; {style}'>(수납 기록 없음)</p>")

        p.append("<hr>")
        msgs = []
        if detail.get("문제검사수"):
            msgs.append(f"검사는 있으나 수납이 없는 항목 {detail['문제검사수']}건")
        if detail.get("문제수납수"):
            msgs.append(f"수납은 있으나 검사기록이 없는 항목 {detail['문제수납수']}건")
        if msgs:
            p.append(f"<p style='{RED}'>→ " + " / ".join(msgs) + " 확인이 필요합니다.</p>")
        else:
            p.append("<p style='color:#0a7d00;'>→ 확인 필요한 항목이 없습니다.</p>")
        p.append("</div>")

        box = QTextEdit(); box.setReadOnly(True); box.setHtml("".join(p))
        lay.addWidget(box)
        btn = QPushButton("닫기"); btn.clicked.connect(self.accept); lay.addWidget(btn)


# =====================================================================
# 메인 윈도우
# =====================================================================
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("EMR 마감검수 도구")
        self.resize(920, 640)
        self.cur_df = None
        self.cur_dt = None
        self.last_data = None

        central = QWidget(); self.setCentralWidget(central)
        root = QVBoxLayout(central)

        top = QHBoxLayout()
        top.addWidget(QLabel("검사일자:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("yyyy-MM-dd")
        self.date_from.setDate(QDate.currentDate().addDays(-1))
        top.addWidget(self.date_from)
        top.addWidget(QLabel("~"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("yyyy-MM-dd")
        self.date_to.setDate(QDate.currentDate().addDays(-1))
        top.addWidget(self.date_to)
        self.run_btn = QPushButton("조회"); self.run_btn.clicked.connect(self.on_run)
        top.addWidget(self.run_btn)
        self.today_btn = QPushButton("오늘"); self.today_btn.clicked.connect(self.on_today)
        top.addWidget(self.today_btn)
        self.week_btn = QPushButton("7일"); self.week_btn.clicked.connect(self.on_week)
        top.addWidget(self.week_btn)
        top.addStretch()
        # 프리코드 구분 필터 (기본 '무료' → 비급여는 숨김)
        top.addWidget(QLabel("프리코드 구분:"))
        self.cmb_gubun = QComboBox()
        self.cmb_gubun.addItems(["무료", "비급여", "전체"])
        self.cmb_gubun.currentIndexChanged.connect(self._refill_free)
        top.addWidget(self.cmb_gubun)
        self.chk_noreason = QCheckBox("할인사유 없는 것만")
        self.chk_noreason.stateChanged.connect(self._refill_free)
        top.addWidget(self.chk_noreason)
        self.export_btn = QPushButton("엑셀 내려받기")
        self.export_btn.clicked.connect(self.on_export)
        self.export_btn.setEnabled(False)
        top.addWidget(self.export_btn)
        root.addLayout(top)

        QShortcut(QKeySequence(Qt.Key_Return), self, activated=self.on_run)
        QShortcut(QKeySequence(Qt.Key_Enter), self, activated=self.on_run)

        self.summary = QLabel("날짜를 선택하고 [조회]를 누르세요.")
        self.summary.setStyleSheet("color:#333; padding:4px;")
        root.addWidget(self.summary)

        # 확인 필요 보기: 전체 / 입력 오류만 / 확인 항목만
        view = QHBoxLayout()
        view.addWidget(QLabel("확인 필요 보기:"))
        self.cmb_view = QComboBox()
        self.cmb_view.addItems(["전체", "입력 오류만", "확인 항목만"])
        self.cmb_view.currentIndexChanged.connect(self._refill_confirm)
        view.addWidget(self.cmb_view)
        self.view_count = QLabel("")
        self.view_count.setStyleSheet("color:#888; padding-left:8px;")
        view.addWidget(self.view_count)
        view.addStretch()
        root.addLayout(view)

        self.tabs = QTabWidget()
        self.tab_confirm = self._make_table(["차트번호", "날짜", "대표 문제", "문제유형", "건수"])
        self.tab_info = self._make_table(["장비/코드", "구분", "환자수", "건수"])
        self.tab_ok = self._make_table(["차트번호", "날짜", "대표 구분", "항목요약", "건수"])
        self.tab_free = self._make_table(["차트번호", "구분", "진료날짜", "수술날짜", "할인사유"])
        self.tabs.addTab(self.tab_confirm, "⚠ 확인 필요")
        self.tabs.addTab(self.tab_info, "❔ 참고(미매핑)")
        self.tabs.addTab(self.tab_ok, "✅ 정상/제외")
        self.tabs.addTab(self.tab_free, "💊 프리코드")
        root.addWidget(self.tabs)
        self.status = QLabel(""); root.addWidget(self.status)

    def _make_table(self, headers):
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.doubleClicked.connect(self.on_row_double)
        return t

    def on_today(self):
        today = QDate.currentDate()
        self.date_from.setDate(today)
        self.date_to.setDate(today)

    def on_week(self):
        today = QDate.currentDate()
        self.date_from.setDate(today.addDays(-6))   # 오늘 포함 최근 7일
        self.date_to.setDate(today)

    def on_run(self):
        if not self.run_btn.isEnabled():
            return
        df = self.date_from.date().toString("yyyy-MM-dd")
        dt = self.date_to.date().toString("yyyy-MM-dd")
        if df > dt:
            QMessageBox.warning(self, "날짜 오류", "시작일이 종료일보다 늦습니다.")
            return
        self.run_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self.status.setText("서버에 요청 중… 잠시 기다려 주세요")
        self.cur_df, self.cur_dt = df, dt
        self.worker = AnalyzeWorker(df, dt)
        self.worker.done.connect(self.on_done)
        self.worker.failed.connect(self.on_failed)
        self.worker.start()

    def on_done(self, data):
        self.last_data = data
        self._confirm_all = data.get("confirm", [])
        self._refill_confirm()
        self._fill_info(self.tab_info, data.get("info", []))
        self._fill_ok(self.tab_ok, data.get("ok", []))
        self._refill_free()
        c = data.get("summary", {})
        n_pt = len(data.get("confirm", []))
        rng = f"{data.get('df','')} ~ {data.get('dt','')}"
        self.summary.setText(
            f"[{rng}]  ⚠ 확인 필요 환자 {n_pt}명   |   "
            f"수납누락 {c.get('수납누락(검사O 수납X)',0)} · "
            f"초과청구 {c.get('초과청구(검사보다 많이 청구)',0)} · "
            f"검사기록없음 {c.get('검사기록없음(수납O 검사X)',0)}   |   "
            f"정상 {c.get('정상',0)} · 무료 {c.get('무료검사',0)}"
        )
        self.tabs.setCurrentIndex(0)
        self.run_btn.setEnabled(True)
        self.export_btn.setEnabled(True)
        self.status.setText("완료. 확인이 필요한 환자를 더블클릭하면 상세가 열립니다.")

    def on_failed(self, msg):
        self.run_btn.setEnabled(True)
        self.status.setText("오류가 발생했습니다.")
        QMessageBox.critical(self, "오류", f"서버 요청 실패:\n{msg}\n\n서버 주소/토큰/네트워크를 확인하세요.")

    def on_export(self):
        """현재 화면(3탭)을 엑셀로 내려받기."""
        if not self.last_data:
            return
        try:
            from openpyxl import Workbook
        except ImportError:
            QMessageBox.warning(self, "엑셀", "openpyxl 이 필요합니다.\n(빌드에 포함되어 있어야 합니다)")
            return
        rng = f"{self.cur_df}_{self.cur_dt}"
        path, _ = QFileDialog.getSaveFileName(
            self, "엑셀로 저장", f"마감검수_{rng}.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        wb = Workbook()
        # 확인필요
        ws1 = wb.active; ws1.title = "확인필요"
        ws1.append(["차트번호", "날짜", "대표 문제", "문제유형", "건수"])
        for row in self.last_data.get("confirm", []):
            ws1.append(list(row))
        # 참고(미매핑)
        ws2 = wb.create_sheet("참고_미매핑")
        ws2.append(["장비/코드", "구분", "환자수", "건수"])
        for row in self.last_data.get("info", []):
            ws2.append(list(row))
        # 정상/제외
        ws3 = wb.create_sheet("정상_제외")
        ws3.append(["차트번호", "날짜", "대표 구분", "항목요약", "건수"])
        for row in self.last_data.get("ok", []):
            ws3.append(list(row))
        try:
            wb.save(path)
            QMessageBox.information(self, "완료", f"저장했습니다:\n{path}")
        except PermissionError:
            QMessageBox.warning(self, "저장 실패", "파일이 열려 있으면 닫고 다시 시도하세요.")

    @staticmethod
    def _split_types(ptype):
        return [t.strip() for t in str(ptype).split("·") if t.strip()]

    def _refill_confirm(self):
        """보기 선택에 맞춰 확인 필요 표를 다시 채움 (서버 재조회 없음)."""
        rows = getattr(self, "_confirm_all", [])
        n_err = sum(1 for r in rows if any(not _is_check(t) for t in self._split_types(r[3])))
        n_chk = sum(1 for r in rows if any(_is_check(t) for t in self._split_types(r[3])))
        sel = self.cmb_view.currentText()
        if sel == "입력 오류만":
            shown = [r for r in rows if any(not _is_check(t) for t in self._split_types(r[3]))]
        elif sel == "확인 항목만":
            shown = [r for r in rows if any(_is_check(t) for t in self._split_types(r[3]))]
        else:
            shown = rows
        self.view_count.setText(f"입력 오류 {n_err}명 · 확인 항목 {n_chk}명 (둘 다 해당하면 양쪽에 표시)"
                                if rows else "")
        self._fill_confirm(self.tab_confirm, shown, sel)

    def _fill_confirm(self, table, rows, view="전체"):
        table.setRowCount(0)
        for pno, date, rep, ptype, cnt in rows:
            r = table.rowCount(); table.insertRow(r)
            types = self._split_types(ptype)
            if view == "입력 오류만":
                key = "·".join(t for t in types if not _is_check(t))
            elif view == "확인 항목만":
                key = "·".join(t for t in types if _is_check(t))
            else:
                key = ptype
            for col, val in enumerate([pno, date, rep, ptype, str(cnt)]):
                item = QTableWidgetItem(str(val))
                if col == 3:
                    ptype_color = key   # 보기에 맞는 분류 기준으로 색 지정
                    if "수납누락" in ptype_color:
                        item.setForeground(QColor("#B00020"))   # 빨강
                    elif "초과청구" in ptype_color:
                        item.setForeground(QColor("#6A1B9A"))   # 보라
                    elif "EMR차트누락" in ptype_color:
                        item.setForeground(QColor("#C2185B"))   # 진분홍
                    elif "주상병오류" in ptype_color:
                        item.setForeground(QColor("#00838F"))   # 청록계
                    elif "건조증상병누락" in ptype_color:
                        item.setForeground(QColor("#5D4037"))   # 갈색계
                    elif "초재진오류" in ptype_color:
                        item.setForeground(QColor("#455A64"))   # 청회색
                    elif "약물치료확인" in ptype_color:
                        item.setForeground(QColor("#2E7D32"))   # 초록
                    elif "옵토맵확인" in ptype_color:
                        item.setForeground(QColor("#0277BD"))   # 파랑
                    elif "망막급여확인" in ptype_color:
                        item.setForeground(QColor("#AD1457"))   # 자주
                    elif "MEIBO확인" in ptype_color:
                        item.setForeground(QColor("#827717"))   # 올리브
                    elif "드림렌즈신규확인" in ptype_color:
                        item.setForeground(QColor("#3949AB"))   # 남색
                    elif "오카스수납확인" in ptype_color:
                        item.setForeground(QColor("#00897B"))   # 청록(진)
                    elif "기본검사확인" in ptype_color:
                        item.setForeground(QColor("#5D4037"))   # 진갈색
                    elif "GAT차팅확인" in ptype_color:
                        item.setForeground(QColor("#6A1B9A"))   # 보라
                    elif "BUT차팅확인" in ptype_color:
                        item.setForeground(QColor("#C2185B"))   # 진분홍
                    elif "GAT수납확인" in ptype_color:
                        item.setForeground(QColor("#1565C0"))   # 진파랑 (12/04)
                    else:
                        item.setForeground(QColor("#B36B00"))   # 주황
                table.setItem(r, col, item)

    def _fill_info(self, table, rows):
        table.setRowCount(0)
        for key, cat, npt, cnt in rows:
            r = table.rowCount(); table.insertRow(r)
            for col, val in enumerate([key, cat, str(npt), str(cnt)]):
                table.setItem(r, col, QTableWidgetItem(str(val)))

    def _fill_ok(self, table, rows):
        table.setRowCount(0)
        for pno, date, rep, summary, cnt in rows:
            r = table.rowCount(); table.insertRow(r)
            for col, val in enumerate([pno, date, rep, summary, str(cnt)]):
                table.setItem(r, col, QTableWidgetItem(str(val)))

    def _refill_free(self):
        """프리코드 탭 채우기 (할인사유 필터 반영)."""
        if not self.last_data:
            return
        rows = self.last_data.get("free_list", [])
        only_noreason = self.chk_noreason.isChecked()
        sel = self.cmb_gubun.currentText()   # 무료 / 비급여 / 전체
        t = self.tab_free
        t.setRowCount(0)
        self._free_codes_cache = {}   # 행 -> 코드리스트 (더블클릭용)
        for item in rows:
            pno, gubun, vdate, sdate, reason = item[0], item[1], item[2], item[3], item[4]
            codes = item[5] if len(item) > 5 else []
            if only_noreason and reason:   # 할인사유 있으면 제외
                continue
            if sel != "전체" and gubun != sel:   # 구분 필터
                continue
            r = t.rowCount(); t.insertRow(r)
            for col, val in enumerate([pno, gubun, vdate, sdate, reason]):
                it = QTableWidgetItem(str(val))
                if col == 1 and gubun == "비급여":
                    it.setForeground(QColor("#6A1B9A"))
                t.setItem(r, col, it)
            self._free_codes_cache[r] = codes

    def on_row_double(self, index):
        table = self.tabs.currentWidget()
        r = index.row()
        try:
            if table is self.tab_free:
                codes = getattr(self, "_free_codes_cache", {}).get(r, [])
                pno = table.item(r, 0).text()
                QMessageBox.information(self, f"{pno} 프리코드",
                                       "\n".join(codes) if codes else "코드 없음")
                return
            if table is self.tab_info:
                key = table.item(r, 0).text(); cat = table.item(r, 1).text()
                data = _api_get("/info_patients",
                                {"df": self.cur_df, "dt": self.cur_dt, "key": key, "cat": cat})
                pts = data.get("patients", [])
                lines = "\n".join(f"{x['pno']}  ({x['date']})" for x in pts[:200])
                if len(pts) > 200:
                    lines += f"\n... 외 {len(pts)-200}명"
                QMessageBox.information(self, f"{key} 대상 환자 {len(pts)}명", lines or "없음")
                return
            pno = table.item(r, 0).text(); date = table.item(r, 1).text()
            detail = _api_get("/detail",
                              {"df": self.cur_df, "dt": self.cur_dt, "pno": pno, "date": date})
            if "error" in detail:
                QMessageBox.warning(self, "상세", detail["error"]); return
            DetailDialog(detail, self).exec()
        except Exception as e:
            QMessageBox.critical(self, "오류", f"서버 요청 실패:\n{e}")


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    w = MainWindow(); w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
