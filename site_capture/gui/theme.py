from __future__ import annotations

from typing import Final


GUI_STYLE_SHEET: Final = """
QMainWindow {
    background: #F5F7FA;
    color: #172033;
    font-family: "A2Z", "Malgun Gothic", sans-serif;
    font-size: 14px;
}

QWidget#pageHeader {
    background: #FFFFFF;
}

QLabel#pageTitle {
    font-size: 21px;
    font-weight: 700;
    color: #172033;
}

QLabel#pageSubtitle, QLabel#helpText {
    color: #64748B;
    font-size: 13px;
    line-height: 1.45;
}

QLabel#emptyHint {
    color: #94A3B8;
    font-size: 13px;
}

QLabel#appFooter {
    color: #94A3B8;
    font-size: 12px;
    padding: 8px 24px 10px;
}

QFrame#card {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
}

QFrame#statusCard {
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
}

QFrame#completionCard {
    background: #F0FDF4;
    border: 1px solid #86EFAC;
    border-radius: 10px;
}

QLabel#cardTitle {
    color: #172033;
    font-size: 16px;
    font-weight: 700;
}

QLabel#summaryTitle {
    color: #15803D;
    font-size: 15px;
    font-weight: 700;
}

QLabel#progressPercent {
    color: #2563EB;
    font-size: 13px;
    font-weight: 700;
}

QLabel#stateBadge, QLabel#headerStatusPill {
    background: #F1F5F9;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    color: #475569;
    font-size: 12px;
    font-weight: 700;
    padding: 3px 10px;
}

QLabel#stateBadge[status="running"], QLabel#headerStatusPill[status="running"] {
    background: #EFF6FF;
    border-color: #BFDBFE;
    color: #1D4ED8;
}

QLabel#stateBadge[status="warning"], QLabel#headerStatusPill[status="warning"] {
    background: #FFFBEB;
    border-color: #FDE68A;
    color: #B45309;
}

QLabel#stateBadge[status="success"], QLabel#headerStatusPill[status="success"] {
    background: #F0FDF4;
    border-color: #BBF7D0;
    color: #15803D;
}

QLabel#stateBadge[status="danger"], QLabel#headerStatusPill[status="danger"] {
    background: #FEF2F2;
    border-color: #FECACA;
    color: #B91C1C;
}

QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 7px;
    padding: 7px 10px;
    selection-background-color: #BFDBFE;
    min-width: 0;
}

QLineEdit#searchFilterEdit {
    min-width: 240px;
}

QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 2px solid #2563EB;
}

QPlainTextEdit#logConsole {
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    font-size: 13px;
    padding: 10px;
}

QListWidget {
    background: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 7px;
    padding: 4px;
    outline: 0;
}

QListWidget::item {
    padding: 6px 8px;
    border-radius: 5px;
}

QListWidget::item:hover:!selected {
    background: #F8FAFC;
}

QListWidget::item:selected {
    background: #EFF6FF;
    color: #1D4ED8;
    font-weight: 700;
}

QPushButton {
    background: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 7px;
    color: #334155;
    min-height: 20px;
    padding: 6px 14px;
    font-size: 14px;
}

QPushButton:hover {
    background: #F8FAFC;
    border-color: #94A3B8;
}

QPushButton:disabled {
    background: #F8FAFC;
    border-color: #E2E8F0;
    color: #94A3B8;
}

QPushButton#primaryButton {
    background: #2563EB;
    border-color: #2563EB;
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#primaryButton:hover {
    background: #1D4ED8;
    border-color: #1D4ED8;
}

QPushButton#primaryButton:disabled {
    background: #93C5FD;
    border-color: #93C5FD;
    color: #FFFFFF;
}

QPushButton#dangerButton {
    background: #FFFFFF;
    border-color: #FCA5A5;
    color: #DC2626;
}

QPushButton#dangerButton:hover {
    background: #FEF2F2;
    border-color: #F87171;
}

QPushButton#dangerButton:disabled {
    background: #F8FAFC;
    border-color: #E2E8F0;
    color: #94A3B8;
}

QPushButton#warningButton {
    background: #F59E0B;
    border-color: #F59E0B;
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#warningButton:hover {
    background: #D97706;
    border-color: #D97706;
}

QPushButton#warningButton:disabled {
    background: #F8FAFC;
    border-color: #E2E8F0;
    color: #94A3B8;
}

QDialog#validationDialog {
    background: #FFFFFF;
}

QLabel#validationDialogTitle {
    color: #172033;
    font-size: 18px;
    font-weight: 700;
}

QFrame#validationMessagePanel {
    background: #EFF6FF;
    border: 1px solid #BFDBFE;
    border-radius: 8px;
}

QLabel#validationDialogMessage {
    color: #1E3A5F;
    font-size: 14px;
}

QTabWidget {
    background: #FFFFFF;
}

QTabWidget::pane {
    border: 0;
    border-top: 1px solid #E2E8F0;
    background: #F5F7FA;
}

QTabWidget::tab-bar {
    left: 24px;
}

QTabBar {
    background: transparent;
}

QTabBar::tab {
    background: transparent;
    border: 0;
    color: #64748B;
    margin-right: 20px;
    padding: 10px 4px;
    font-size: 14px;
}

QTabBar::tab:hover:!selected {
    color: #172033;
}

QTabBar::tab:selected {
    border-bottom: 2px solid #2563EB;
    color: #1D4ED8;
    font-weight: 700;
}

QGroupBox#advancedSettings {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    font-size: 16px;
    font-weight: 700;
    color: #172033;
    margin-top: 0;
    padding: 40px 20px 18px 20px;
}

QGroupBox#advancedSettings::title {
    subcontrol-origin: padding;
    subcontrol-position: top left;
    left: 20px;
    top: 16px;
    padding: 0;
    background: transparent;
}

QProgressBar {
    background: #E2E8F0;
    border: 0;
    border-radius: 4px;
    height: 8px;
}

QProgressBar::chunk {
    background: #2563EB;
    border-radius: 4px;
}

QTableWidget {
    background: #FFFFFF;
    alternate-background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    gridline-color: #E2E8F0;
    selection-background-color: #DBEAFE;
    selection-color: #172033;
    outline: 0;
}

QTableWidget::item {
    padding: 4px 6px;
}

QHeaderView::section {
    background: #F8FAFC;
    border: 0;
    border-bottom: 1px solid #E2E8F0;
    color: #475569;
    font-weight: 700;
    padding: 8px 9px;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}

QScrollBar::handle:vertical {
    background: #CBD5E1;
    border-radius: 4px;
    min-height: 24px;
}

QScrollBar::handle:vertical:hover {
    background: #94A3B8;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0;
}

QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 2px;
}

QScrollBar::handle:horizontal {
    background: #CBD5E1;
    border-radius: 4px;
    min-width: 24px;
}

QScrollBar::handle:horizontal:hover {
    background: #94A3B8;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0;
}
"""
