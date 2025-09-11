# main.py — LocalShot (Windows 11)
# pip install PySide6 keyboard

from __future__ import annotations
import sys, math, datetime as dt
from pathlib import Path

from PySide6.QtCore import Qt, QRect, QPoint, QPointF, QSize, QTimer, QSettings, Slot
from PySide6.QtGui import (
    QGuiApplication, QPainter, QPen, QColor, QPixmap, QFont,
    QIcon, QPainterPath
)
from PySide6.QtWidgets import (
    QApplication, QWidget, QSystemTrayIcon, QMenu, QFileDialog, QMessageBox,
    QDialog, QFormLayout, QSpinBox, QComboBox, QCheckBox, QLineEdit,
    QPushButton, QLabel, QHBoxLayout
)

APP_NAME = "LocalShot"
ORG_NAME = "LocalShot"
ORG_DOMAIN = "localshot"

SAVE_DIR = Path.home() / "Pictures" / "Screenshots"
SAVE_DIR.mkdir(parents=True, exist_ok=True)

DEFAULTS = {
    "format": "PNG",            # PNG | JPEG
    "jpeg_quality": 95,         # 1..100
    "copy_to_clipboard": True,
    "auto_save": True,
    "save_dir": str(SAVE_DIR),
    "file_name": "screenshot_%Y-%m-%d_%H-%M-%S",
    "delay_sec": 0,
    "hotkey": "ctrl+shift+s",
}

# ---------------- utils ----------------

def gather_screens() -> tuple[QRect, list[tuple[QPixmap, QPoint]]]:
    """
    Повертає:
      virt_rect — межі віртуального робочого столу (логічні координати)
      shots — список (знімок екрана, офсет у межах virt_rect)
    HiDPI: кожний shot вже містить DPR, Qt намалює без розмивання.
    """
    screens = QGuiApplication.screens()
    if not screens:
        s = QGuiApplication.primaryScreen()
        return s.geometry(), [(s.grabWindow(0), QPoint(0, 0))]

    min_x = min(s.geometry().x() for s in screens)
    min_y = min(s.geometry().y() for s in screens)
    max_r = max(s.geometry().x() + s.geometry().width() for s in screens)
    max_b = max(s.geometry().y() + s.geometry().height() for s in screens)
    virt_rect = QRect(min_x, min_y, max_r - min_x, max_b - min_y)

    shots = []
    for s in screens:
        shot = s.grabWindow(0)  # має власний DPR
        off = QPoint(s.geometry().x() - virt_rect.x(),
                     s.geometry().y() - virt_rect.y())
        shots.append((shot, off))
    return virt_rect, shots

def timestamped_path(save_dir: Path, base: str, ext: str) -> Path:
    stamp = dt.datetime.now().strftime(base)
    return save_dir / f"{stamp}.{ext.lower()}"

def pixelate_region(img: QPixmap, rect: QRect, block: int = 12) -> QPixmap:
    """Пікселізація (імітація blur) у прямокутнику rect поверх `img`."""
    if rect.isNull() or rect.width() <= 0 or rect.height() <= 0:
        return img
    rect = rect.intersected(QRect(QPoint(0, 0), img.size()))
    if rect.isNull():
        return img
    sub = img.copy(rect)
    small = sub.scaled(max(1, rect.width() // block), max(1, rect.height() // block))
    pixelated = small.scaled(rect.size())
    p = QPainter(img)
    p.setRenderHint(QPainter.SmoothPixmapTransform, False)
    p.drawPixmap(rect.topLeft(), pixelated)
    p.end()
    return img

def draw_arrow(p: QPainter, start: QPointF, end: QPointF, width: int = 3):
    pen = p.pen(); pen.setWidth(width); p.setPen(pen)
    p.drawLine(start, end)
    angle = math.atan2(end.y() - start.y(), end.x() - start.x())
    head_len = 12 + width * 2
    left = QPointF(end.x() - head_len * math.cos(angle - math.pi/6),
                   end.y() - head_len * math.sin(angle - math.pi/6))
    right = QPointF(end.x() - head_len * math.cos(angle + math.pi/6),
                    end.y() - head_len * math.sin(angle + math.pi/6))
    path = QPainterPath(end); path.lineTo(left); path.lineTo(right); path.closeSubpath()
    p.fillPath(path, p.pen().color())

# ------------- settings -------------

class Settings:
    def __init__(self):
        self.qs = QSettings(ORG_NAME, APP_NAME)
        self._d = DEFAULTS.copy()
        self.load()
    def load(self):
        for k, v in DEFAULTS.items(): self._d[k] = self.qs.value(k, v)
        self._d["jpeg_quality"] = int(self._d.get("jpeg_quality", 95))
        self._d["copy_to_clipboard"] = str(self._d.get("copy_to_clipboard", "true")).lower() in ("1","true","yes")
        self._d["auto_save"] = str(self._d.get("auto_save", "true")).lower() in ("1","true","yes")
        self._d["delay_sec"] = int(self._d.get("delay_sec", 0))
    def save(self):
        for k, v in self._d.items(): self.qs.setValue(k, v)
    def __getitem__(self, k): return self._d[k]
    def __setitem__(self, k, v): self._d[k] = v

class SettingsDialog(QDialog):
    def __init__(self, s: Settings, parent=None):
        super().__init__(parent)
        self.s = s
        self.setWindowTitle("Налаштування LocalShot")
        form = QFormLayout(self)

        self.cb_fmt = QComboBox(); self.cb_fmt.addItems(["PNG","JPEG"])
        self.cb_fmt.setCurrentText(self.s["format"]); form.addRow("Формат:", self.cb_fmt)

        self.sp_q = QSpinBox(); self.sp_q.setRange(1,100); self.sp_q.setValue(int(self.s["jpeg_quality"]))
        form.addRow("Якість JPEG:", self.sp_q)

        self.ch_clip = QCheckBox("Копіювати в буфер"); self.ch_clip.setChecked(bool(self.s["copy_to_clipboard"]))
        form.addRow(self.ch_clip)

        self.ch_auto = QCheckBox("Автозбереження у файл"); self.ch_auto.setChecked(bool(self.s["auto_save"]))
        form.addRow(self.ch_auto)

        row = QHBoxLayout()
        self.le_dir = QLineEdit(self.s["save_dir"]); btn_b = QPushButton("…")
        row.addWidget(self.le_dir); row.addWidget(btn_b); form.addRow("Папка збереження:", row)

        self.le_name = QLineEdit(self.s["file_name"]); form.addRow("Шаблон імені:", self.le_name)

        self.sp_delay = QSpinBox(); self.sp_delay.setRange(0,10); self.sp_delay.setValue(int(self.s["delay_sec"]))
        form.addRow("Затримка (сек):", self.sp_delay)

        self.le_hot = QLineEdit(self.s["hotkey"]); form.addRow("Глобальний хоткей:", self.le_hot)

        r2 = QHBoxLayout(); ok = QPushButton("Зберегти"); cancel = QPushButton("Скасувати")
        r2.addWidget(ok); r2.addWidget(cancel); form.addRow(r2)

        btn_b.clicked.connect(self._browse); ok.clicked.connect(self._apply); cancel.clicked.connect(self.reject)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Папка", self.le_dir.text())
        if d: self.le_dir.setText(d)

    def _apply(self):
        self.s["format"] = self.cb_fmt.currentText()
        self.s["jpeg_quality"] = self.sp_q.value()
        self.s["copy_to_clipboard"] = self.ch_clip.isChecked()
        self.s["auto_save"] = self.ch_auto.isChecked()
        self.s["save_dir"] = self.le_dir.text()
        self.s["file_name"] = self.le_name.text()
        self.s["delay_sec"] = self.sp_delay.value()
        self.s["hotkey"] = self.le_hot.text()
        self.s.save()
        self.accept()

# ------------- overlay + HUD -------------

class Tool:
    RECT="rect"; ARROW="arrow"; TEXT="text"; PEN="pen"; BLUR="blur"

class ToolHUD(QWidget):
    """Видима панель інструментів поверх оверлею."""
    def __init__(self, ov: 'SnipOverlay'):
        super().__init__(ov)
        self.ov = ov
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.setStyleSheet("background: rgba(30,30,30,200); color: white; border-radius: 10px;")
        lay = QHBoxLayout(self); lay.setContentsMargins(10,6,10,6); lay.setSpacing(6)

        def mkbtn(text, tip, cb, checkable=False, checked=False):
            b = QPushButton(text, self); b.setToolTip(tip)
            b.setCheckable(checkable)
            if checkable: b.setChecked(checked)
            b.clicked.connect(cb)
            b.setStyleSheet("QPushButton{padding:4px 8px;} QPushButton:checked{background:#0078d7;}")
            return b

        self.btn_rect  = mkbtn("Rect",   "1", lambda: self.set_tool(Tool.RECT),  True, True)
        self.btn_arrow = mkbtn("Arrow",  "2", lambda: self.set_tool(Tool.ARROW), True)
        self.btn_text  = mkbtn("Text",   "3", lambda: self.set_tool(Tool.TEXT),  True)
        self.btn_pen   = mkbtn("Marker", "4", lambda: self.set_tool(Tool.PEN),   True)
        self.btn_blur  = mkbtn("Blur",   "5", lambda: self.set_tool(Tool.BLUR),  True)
        self.tool_buttons = [self.btn_rect, self.btn_arrow, self.btn_text, self.btn_pen, self.btn_blur]
        for b in self.tool_buttons: lay.addWidget(b)

        lay.addWidget(QLabel("|", self))
        self.btn_copy  = mkbtn("Copy", "Ctrl+C", self.ov._copy_to_clipboard_only)
        self.btn_save  = mkbtn("Save", "Enter",  self.ov._finalize_capture)
        self.btn_cancel= mkbtn("Cancel", "Esc",  self.ov._teardown)
        lay.addWidget(self.btn_copy); lay.addWidget(self.btn_save); lay.addWidget(self.btn_cancel)
        self.adjustSize()

    def set_tool(self, tool):
        self.ov.current_tool = tool
        for b in self.tool_buttons: b.setChecked(False)
        {Tool.RECT:self.btn_rect, Tool.ARROW:self.btn_arrow, Tool.TEXT:self.btn_text,
         Tool.PEN:self.btn_pen, Tool.BLUR:self.btn_blur}[tool].setChecked(True)

    def place_top_center(self):
        W, H = self.width(), self.height()
        R = self.ov.rect()
        x = (R.width() - W)//2
        y = 20
        self.setGeometry(x, y, W, H)
        self.show()

class SnipOverlay(QWidget):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.s = settings
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_DeleteOnClose, True)  # щоб гарантовано знищити HUD
        self.setMouseTracking(True)

        self.base_layer: QPixmap|None = None
        self.annotation_layer: QPixmap|None = None
        self.temp_layer: QPixmap|None = None
        self.virt_rect: QRect|None = None

        self.origin: QPoint|None = None
        self.selection = QRect()
        self.current_tool = Tool.RECT
        self.pen_color = QColor(0,120,215)
        self.pen_width = 3
        self.marker_alpha = 120
        self.drawing = False

        delay = int(self.s["delay_sec"]) if self.s else 0
        if delay > 0:
            self.setWindowOpacity(0.01)
            QTimer.singleShot(delay * 1000, self._grab_after_delay)
        else:
            self._grab_after_delay()

    def _grab_after_delay(self):
        # Отримуємо межі вірт.столу і знімки кожного екрана
        self.virt_rect, screen_shots = gather_screens()

        # Будуємо різкий базовий шар (без згладжування)
        self.base_layer = QPixmap(self.virt_rect.size())
        self.base_layer.fill(Qt.transparent)
        p = QPainter(self.base_layer)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)  # критично для різкості
        for shot, off in screen_shots:
            p.drawPixmap(off, shot)  # Qt врахує DPR shot-а
        p.end()

        # Прозорі шари
        self.annotation_layer = QPixmap(self.base_layer.size()); self.annotation_layer.fill(Qt.transparent)
        self.temp_layer = QPixmap(self.base_layer.size()); self.temp_layer.fill(Qt.transparent)

        # Покриваємо весь віртуальний стіл
        self.setGeometry(self.virt_rect)
        self.setWindowOpacity(1.0)

        # HUD
        self.hud = ToolHUD(self); self.hud.place_top_center()
        self.show()

    def paintEvent(self, _):
        if self.base_layer is None: return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)  # не розмивати
        p.drawPixmap(0, 0, self.base_layer)
        p.fillRect(self.rect(), QColor(0,0,0,80))  # затемнення
        if not self.selection.isNull():
            p.drawPixmap(self.selection.topLeft(), self.base_layer.copy(self.selection))
            pen = QPen(QColor(0,120,215), 2)
            p.setPen(pen); p.setBrush(QColor(0,120,215,30)); p.drawRect(self.selection)
        p.drawPixmap(0, 0, self.annotation_layer)
        p.drawPixmap(0, 0, self.temp_layer)
        p.end()

    def resizeEvent(self, e):
        try:
            if hasattr(self, "hud") and self.hud: self.hud.place_top_center()
        except Exception:
            pass
        super().resizeEvent(e)

    def mousePressEvent(self, e):
        if self.base_layer is None: return
        if e.button() == Qt.RightButton:
            if not self.drawing: self._teardown()
            return
        if e.button() == Qt.LeftButton:
            if self.current_tool == Tool.TEXT:
                from PySide6.QtWidgets import QInputDialog
                pos = e.position().toPoint()
                text, ok = QInputDialog.getText(self, "Додати текст", "Введіть текст:")
                if ok and text:
                    ap = QPainter(self.annotation_layer)
                    ap.setRenderHint(QPainter.Antialiasing)
                    ap.setPen(QPen(self.pen_color, self.pen_width))
                    f = QFont(); f.setPointSize(14); ap.setFont(f)
                    ap.drawText(pos, text); ap.end()
                    if self.selection.isNull():
                        self.selection = QRect(pos - QPoint(5, 20), QSize(200, 30))
                    self.update()
                return
            self.origin = e.position().toPoint()
            self.drawing = True
            if self.current_tool in (Tool.RECT, Tool.ARROW, Tool.BLUR):
                self.temp_layer.fill(Qt.transparent)

    def mouseMoveEvent(self, e):
        if not self.drawing or self.origin is None: return
        pos = e.position().toPoint()
        if self.current_tool in (Tool.RECT, Tool.ARROW, Tool.BLUR):
            self.temp_layer.fill(Qt.transparent)
            tp = QPainter(self.temp_layer); tp.setRenderHint(QPainter.Antialiasing)
            pen = QPen(self.pen_color, self.pen_width)
            if self.current_tool == Tool.BLUR: pen.setStyle(Qt.DashLine)
            tp.setPen(pen)
            if self.current_tool == Tool.ARROW:
                draw_arrow(tp, self.origin, pos, self.pen_width)
            else:
                tp.setBrush(QColor(self.pen_color.red(), self.pen_color.green(), self.pen_color.blue(), 40))
                tp.drawRect(QRect(self.origin, pos).normalized())
            tp.end()
        elif self.current_tool == Tool.PEN:
            ap = QPainter(self.annotation_layer); ap.setRenderHint(QPainter.Antialiasing)
            pen = QPen(QColor(self.pen_color.red(), self.pen_color.green(), self.pen_color.blue(), self.marker_alpha),
                       self.pen_width*2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            ap.setPen(pen); ap.drawLine(self.origin, pos); ap.end()
            self.origin = pos
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.origin is None: return
        end = e.position().toPoint()
        rect = QRect(self.origin, end).normalized()
        if self.current_tool == Tool.RECT:
            ap = QPainter(self.annotation_layer); ap.setRenderHint(QPainter.Antialiasing)
            ap.setPen(QPen(self.pen_color, self.pen_width)); ap.setBrush(Qt.transparent)
            ap.drawRect(rect); ap.end()
        elif self.current_tool == Tool.ARROW:
            ap = QPainter(self.annotation_layer); ap.setRenderHint(QPainter.Antialiasing)
            ap.setPen(QPen(self.pen_color, self.pen_width)); draw_arrow(ap, self.origin, end, self.pen_width); ap.end()
        elif self.current_tool == Tool.BLUR:
            self.base_layer = pixelate_region(self.base_layer, rect, block=12)
        if self.selection.isNull(): self.selection = rect
        self.drawing = False; self.origin = None; self.temp_layer.fill(Qt.transparent); self.update()

    def mouseDoubleClickEvent(self, e): self._finalize_capture()

    def keyPressEvent(self, e):
        k, m = e.key(), e.modifiers()
        if k == Qt.Key_Escape: self._teardown(); return
        if k in (Qt.Key_Return, Qt.Key_Enter): self._finalize_capture(); return
        if k == Qt.Key_1: self.current_tool = Tool.RECT
        elif k == Qt.Key_2: self.current_tool = Tool.ARROW
        elif k == Qt.Key_3: self.current_tool = Tool.TEXT
        elif k == Qt.Key_4: self.current_tool = Tool.PEN
        elif k == Qt.Key_5: self.current_tool = Tool.BLUR
        elif k == Qt.Key_C and (m & Qt.ControlModifier): self._copy_to_clipboard_only(); return
        elif k == Qt.Key_Delete: self.annotation_layer.fill(Qt.transparent)
        if hasattr(self, "hud"): self.hud.set_tool(self.current_tool)
        self.update()

    def _final_image(self) -> QPixmap:
        base = QPixmap(self.base_layer)
        p = QPainter(base); p.drawPixmap(0, 0, self.annotation_layer); p.end()
        target = self.selection if not self.selection.isNull() else QRect(QPoint(0,0), base.size())
        return base.copy(target)

    def _copy_to_clipboard_only(self):
        img = self._final_image()
        QGuiApplication.clipboard().setPixmap(img)
        self._teardown()

    def _finalize_capture(self):
        img = self._final_image()
        if self.s["copy_to_clipboard"]:
            QGuiApplication.clipboard().setPixmap(img)
        if self.s["auto_save"]:
            fmt = (self.s["format"] or "PNG").upper()
            out_dir = Path(self.s["save_dir"]) if self.s["save_dir"] else SAVE_DIR
            out_dir.mkdir(parents=True, exist_ok=True)
            path = timestamped_path(out_dir, self.s["file_name"], fmt)
            if fmt == "PNG":
                ok = img.save(str(path), "PNG")
            else:
                ok = img.save(str(path), "JPG", int(self.s["jpeg_quality"]))
            if not ok: QMessageBox.warning(self, "Помилка", f"Не вдалося зберегти файл: {path}")
        self._teardown()

    def _teardown(self):
        try:
            if hasattr(self, "hud") and self.hud:
                self.hud.hide()
                self.hud.deleteLater()
                self.hud = None
        except Exception:
            pass
        self.hide()
        self.close()

    def closeEvent(self, e):
        try:
            if hasattr(self, "hud") and self.hud:
                self.hud.hide()
                self.hud.deleteLater()
                self.hud = None
        except Exception:
            pass
        e.accept()

# ------------- tray -------------

class TrayApp(QSystemTrayIcon):
    def __init__(self, app: QApplication, s: Settings):
        super().__init__(make_default_icon())
        self.app = app; self.s = s
        self.setToolTip(f"{APP_NAME} — локальні скріншоти")
        m = QMenu()
        act_new = m.addAction("Новий знімок (Ctrl+Shift+S)")
        act_settings = m.addAction("Налаштування…")
        act_quit = m.addAction("Вихід")
        act_new.triggered.connect(self.new_snip)
        act_settings.triggered.connect(self.open_settings)
        act_quit.triggered.connect(app.quit)
        self.setContextMenu(m)
        self.show()
        self._install_hotkey()

    def _install_hotkey(self):
        try:
            import keyboard  # може потребувати запуск від Адміна
            hot = self.s["hotkey"] or "ctrl+shift+s"
            keyboard.add_hotkey(hot, self.new_snip)
            print(f"[LocalShot] Глобальний хоткей активовано: {hot}")
        except Exception as e:
            print(f"[LocalShot] Не вдалося встановити хоткей: {e}")

    @Slot()
    def new_snip(self):
        print("[LocalShot] Старт знімка")
        self.overlay = SnipOverlay(self.s)
        self.overlay.show()

    @Slot()
    def open_settings(self):
        dlg = SettingsDialog(self.s)
        if dlg.exec():
            self._install_hotkey()

# ------------- app -------------

def make_default_icon() -> QIcon:
    pm = QPixmap(64, 64); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(0,120,215)); p.setPen(Qt.white)
    p.drawRoundedRect(4,4,56,56,12,12); p.drawText(pm.rect(), Qt.AlignCenter, "LS")
    p.end()
    return QIcon(pm)

def main():
    # ВАЖЛИВО: HiDPI для чітких скрінів
    QGuiApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    QApplication.setApplicationName(APP_NAME)
    QApplication.setOrganizationName(ORG_NAME)
    QApplication.setOrganizationDomain(ORG_DOMAIN)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # для трей-додатка

    s = Settings()

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, APP_NAME, "Системний трей недоступний — відкриваю знімок одразу.")
        ov = SnipOverlay(s); ov.show()
        return app.exec()

    tray = TrayApp(app, s)
    if "--now" in sys.argv: tray.new_snip()
    print("[LocalShot] Запущено. Інструменти: 1-Rect, 2-Arrow, 3-Text, 4-Marker, 5-Blur. Enter—зберегти, Ctrl+C—буфер, Esc—вихід.")
    return app.exec()

if __name__ == "__main__":
    sys.exit(main())
