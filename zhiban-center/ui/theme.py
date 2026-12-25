"""Modern light-dashboard palette, QSS, Card widget and inline SVG icons."""

from __future__ import annotations

from PyQt5 import QtCore, QtGui, QtWidgets

PRIMARY = "#1d4ed8"
BG = "#f4f6fa"
CARD = "#ffffff"
TEXT = "#0f172a"
MUTED = "#64748b"
BORDER = "#e5eaf2"
GREEN = "#047857"
AMBER = "#b45309"
RED = "#b91c1c"

QSS = f"""
QMainWindow, QWidget#root, QScrollArea, QScrollArea > QWidget > QWidget {{
    background: {BG};
    color: {TEXT};
}}
QFrame#sidebar {{ background: #FFFFFF; border-right: 1px solid {BORDER}; }}
QFrame#topbar  {{ background: #FFFFFF; border-bottom: 1px solid {BORDER}; }}
QLabel#brand {{ color: {TEXT}; font-size: 15pt; font-weight: 700; padding: 16px 6px 2px 16px; }}
QLabel#subbrand {{ color: {MUTED}; font-size: 9pt; padding: 0 6px 12px 16px; }}

QLabel#pageTitle {{ font-size: 18pt; font-weight: 700; color: {TEXT}; padding: 2px 0 6px 0; }}
QLabel#cardTitle {{ font-size: 11pt; font-weight: 700; color: {TEXT}; }}
QFrame#card {{ background: #FFFFFF; border: 1px solid {BORDER}; border-radius: 12px; }}
QGroupBox {{ background: #FFFFFF; border: 1px solid {BORDER}; border-radius: 12px; margin-top: 14px; padding: 14px 14px 12px 14px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 14px; top: 2px; padding: 0 6px; color: {TEXT}; font-size: 11pt; font-weight: 700; }}
QGroupBox#dangerZone {{ background: #FFF7F7; border: 1px solid #FECACA; border-radius: 12px; }}
QGroupBox#dangerZone::title {{ color: {RED}; }}
QLabel#bigvalue, QLabel#metricValue {{ font-size: 20pt; font-weight: 700; color: {TEXT}; }}
QLabel#metricSmall {{ font-size: 15pt; font-weight: 700; color: {TEXT}; }}
QLabel#hint {{ color: {MUTED}; font-size: 9pt; }}
QLabel#monoHint {{ color: #475569; font-family: Consolas, "Microsoft YaHei UI"; font-size: 9pt; }}

QPushButton {{
    background: #FFFFFF; color: #1E293B;
    border: 1px solid #D8E0EC; border-radius: 8px;
    min-height: 32px; padding: 0 14px; font-size: 10pt;
}}
QPushButton:hover {{ background: #F8FAFF; border-color: #60A5FA; color: {PRIMARY}; }}
QPushButton:pressed {{ background: #EFF6FF; border-color: {PRIMARY}; }}
QPushButton:disabled {{ color: #94A3B8; background: #F8FAFC; border-color: #E8EEF5; }}
QPushButton:focus {{ outline: none; border-color: #3B82F6; }}

QPushButton[nav="true"] {{
    background: transparent; border: none; border-radius: 8px;
    text-align: left; min-height: 40px; padding: 0 14px;
    font-size: 10.5pt; color: #334155; margin: 1px 12px;
}}
QPushButton[nav="true"]:hover {{ background: #F1F5F9; color: {TEXT}; }}
QPushButton[nav="true"]:checked {{ background: #EFF6FF; color: {PRIMARY}; font-weight: 700; }}

QPushButton[primary="true"] {{ background: {PRIMARY}; color: #FFFFFF; border: 1px solid {PRIMARY}; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: #1E40AF; border-color: #1E40AF; }}
QPushButton[primary="true"]:pressed {{ background: #1E3A8A; }}
QPushButton[primary="true"]:disabled {{ background: #93C5FD; border-color: #93C5FD; color: #EFF6FF; }}

QPushButton[danger="true"] {{ background: #FEF2F2; color: {RED}; border: 1px solid #FECACA; }}
QPushButton[danger="true"]:hover {{ background: #FEE2E2; color: #991B1B; border-color: #FCA5A5; }}
QPushButton[recording="true"] {{ background: #DC2626; color: #FFFFFF; border: 1px solid #DC2626; font-weight: 600; }}
QPushButton[recording="true"]:hover {{ background: #B91C1C; border-color: #B91C1C; }}

QLabel#pill, QLabel#pill_ok, QLabel#pill_warn, QLabel#pill_bad, QLabel#pill_info {{
    border-radius: 13px; padding: 2px 10px; font-size: 9pt; font-weight: 600;
}}
QLabel#pill {{ background: #F1F5F9; color: #475569; border: 1px solid #E2E8F0; }}
QLabel#pill_ok {{ background: #ECFDF5; color: {GREEN}; border: 1px solid #A7F3D0; }}
QLabel#pill_warn {{ background: #FFFBEB; color: {AMBER}; border: 1px solid #FDE68A; }}
QLabel#pill_bad {{ background: #FEF2F2; color: {RED}; border: 1px solid #FECACA; }}
QLabel#pill_info {{ background: #EFF6FF; color: {PRIMARY}; border: 1px solid #BFDBFE; }}

QLabel#banner_warn {{ background: #FFFBEB; border: 1px solid #FCD34D; border-left: 4px solid #D97706; border-radius: 8px; padding: 10px 14px; color: #92400E; font-size: 10pt; }}
QLabel#banner_bad {{ background: #FEF2F2; border: 1px solid #FCA5A5; border-left: 4px solid #DC2626; border-radius: 8px; padding: 10px 14px; color: #991B1B; font-size: 10pt; }}

QProgressBar {{
    border: none; border-radius: 5px; background: #E8EEF7;
    max-height: 10px; min-height: 10px; height: 10px;
}}
QProgressBar::chunk {{ background: #2563EB; border-radius: 5px; }}

QLineEdit, QComboBox, QSpinBox {{
    background: #FFFFFF; border: 1px solid #D8E0EC; border-radius: 8px;
    min-height: 32px; padding: 0 10px; font-size: 10pt; color: {TEXT};
    selection-background-color: #DBEAFE;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: #3B82F6; }}
QComboBox::drop-down {{ border: none; width: 28px; background: transparent; }}
QComboBox QAbstractItemView {{
    background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px;
    padding: 4px; outline: none; selection-background-color: #EFF6FF; selection-color: {PRIMARY};
}}
QComboBox QAbstractItemView::item {{ min-height: 28px; padding: 0 8px; border-radius: 4px; }}

QPlainTextEdit, QTextEdit {{
    background: #FBFCFE; border: 1px solid #E2E8F0; border-radius: 8px;
    padding: 8px; font-family: Consolas, "Microsoft YaHei UI"; font-size: 9.5pt;
    color: #334155; selection-background-color: #DBEAFE;
}}

QTableWidget, QListWidget {{
    background: #FFFFFF; alternate-background-color: #F8FAFC;
    border: 1px solid {BORDER}; border-radius: 8px;
    gridline-color: transparent; font-size: 10pt; color: #1E293B;
    selection-background-color: #EFF6FF; selection-color: {PRIMARY};
}}
QTableWidget::item {{ border-bottom: 1px solid #F1F5F9; padding: 4px 8px; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: #EFF6FF; color: {PRIMARY}; }}
QListWidget::item {{ min-height: 34px; padding: 0 10px; border-bottom: 1px solid #F1F5F9; border-radius: 4px; }}
QHeaderView::section {{
    background: #F8FAFC; color: #475569; font-weight: 600; font-size: 9.5pt;
    border: none; border-bottom: 1px solid {BORDER}; padding: 8px; text-align: left;
}}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; background: #FFFFFF; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 16px; border-bottom: 2px solid transparent; font-size: 10pt; }}
QTabBar::tab:selected {{ color: {PRIMARY}; font-weight: 600; border-bottom: 2px solid {PRIMARY}; }}
QTabBar::tab:hover:!selected {{ color: #1E293B; background: #F8FAFC; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #CBD5E1; border-radius: 4px; min-height: 32px; }}
QScrollBar::handle:vertical:hover {{ background: #94A3B8; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; background: none; border: none; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #CBD5E1; border-radius: 4px; min-width: 32px; }}
QScrollBar::handle:horizontal:hover {{ background: #94A3B8; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; background: none; border: none; }}

QCheckBox {{ font-size: 10pt; color: #334155; spacing: 6px; background: transparent; }}
QToolTip {{ background: {TEXT}; color: #FFFFFF; border: none; padding: 6px 8px; font-size: 9pt; }}
QStatusBar {{ background: #FFFFFF; border-top: 1px solid {BORDER}; color: #475569; font-size: 9pt; }}
"""


class Card(QtWidgets.QFrame):
    """Modern rounded white card with header title and body layout (no QGroupBox border bite)."""

    def __init__(self, title: str = "", subtitle: str = "", parent=None, shadow: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 16)
        outer.setSpacing(10)
        self.header_extra = QtWidgets.QHBoxLayout()
        self.header_extra.setContentsMargins(0, 0, 0, 0)
        if title or subtitle:
            head = QtWidgets.QHBoxLayout()
            head.setContentsMargins(0, 0, 0, 0)
            t = QtWidgets.QLabel(title)
            t.setObjectName("cardTitle")
            head.addWidget(t)
            if subtitle:
                s = QtWidgets.QLabel(subtitle)
                s.setObjectName("hint")
                head.addWidget(s)
            head.addLayout(self.header_extra, 1)
            outer.addLayout(head)
        self.body = QtWidgets.QVBoxLayout()
        self.body.setSpacing(7)
        self.body.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(self.body, 1)
        if shadow:
            eff = QtWidgets.QGraphicsDropShadowEffect(self)
            eff.setBlurRadius(24)
            eff.setOffset(0, 3)
            eff.setColor(QtGui.QColor(15, 23, 42, 16))
            self.setGraphicsEffect(eff)


def card(title: str, subtitle: str = "", parent=None) -> Card:
    return Card(title, subtitle, parent)


def pill(text: str, level: str = "neutral") -> QtWidgets.QLabel:
    """Create a compact status pill. level: ok|warn|bad|info|neutral."""
    mapping = {"ok": "pill_ok", "warn": "pill_warn", "bad": "pill_bad", "info": "pill_info"}
    label = QtWidgets.QLabel(text)
    label.setObjectName(mapping.get(level, "pill"))
    label.setSizePolicy(QtWidgets.QSizePolicy.Maximum, QtWidgets.QSizePolicy.Maximum)
    label.setFixedHeight(26)
    return label


def restyle(widget) -> None:
    """Re-apply the application QSS after changing an objectName or property."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


_SVG_PATHS: dict[str, str] = {
    "dashboard": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    "mic": '<path d="M12 2a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/><path d="M19 10v1a7 7 0 0 1-14 0v-1"/><line x1="12" y1="18" x2="12" y2="22"/><line x1="8" y1="22" x2="16" y2="22"/>',
    "music": '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    "screen": '<rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/>',
    "tools": '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
    "links": '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>',
    "refresh": '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
}
_ICON_CACHE: dict[tuple[str, str], QtGui.QIcon] = {}


def svg_icon(name: str, color: str = "#64748B", size: int = 20) -> QtGui.QIcon:
    """Render an inline Feather-style SVG to QIcon (zero external dependencies)."""
    key = (name, color)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    try:
        from PyQt5.QtSvg import QSvgRenderer
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
            f'fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
            f'{_SVG_PATHS.get(name, _SVG_PATHS["dashboard"])}</svg>'
        )
        renderer = QSvgRenderer(QtCore.QByteArray(svg.encode("utf-8")))
        dpr = QtWidgets.QApplication.instance().devicePixelRatio() if QtWidgets.QApplication.instance() else 1.0
        px = int(round(size * dpr))
        pix = QtGui.QPixmap(px, px)
        pix.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(pix)
        renderer.render(painter)
        painter.end()
        icon = QtGui.QIcon(pix)
        _ICON_CACHE[key] = icon
        return icon
    except Exception:
        return QtGui.QIcon()
