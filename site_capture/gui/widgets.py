from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QVBoxLayout,
    QWidget,
)


def create_card(title: str, help_text: str = "") -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(20, 18, 20, 20)
    layout.setSpacing(12)
    title_label = QLabel(title)
    title_label.setObjectName("cardTitle")
    layout.addWidget(title_label)
    if help_text:
        label = QLabel(help_text)
        label.setObjectName("helpText")
        label.setWordWrap(True)
        layout.addWidget(label)
    return card, layout


def tab_layout(tab: QWidget) -> QVBoxLayout:
    layout = QVBoxLayout(tab)
    layout.setContentsMargins(24, 20, 24, 24)
    layout.setSpacing(16)
    return layout


def show_validation_message(parent: QWidget, message: str) -> None:
    dialog = QDialog(parent)
    dialog.setObjectName("validationDialog")
    dialog.setAccessibleName("입력 안내")
    dialog.setWindowTitle("입력 내용을 확인하세요")
    dialog.setModal(True)
    dialog.setMinimumWidth(400)
    dialog.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(28, 24, 28, 24)
    layout.setSpacing(16)

    title = QLabel("입력 내용을 확인하세요")
    title.setObjectName("validationDialogTitle")
    layout.addWidget(title)

    message_panel = QFrame()
    message_panel.setObjectName("validationMessagePanel")
    message_layout = QVBoxLayout(message_panel)
    message_layout.setContentsMargins(16, 14, 16, 14)

    message_label = QLabel(message)
    message_label.setObjectName("validationDialogMessage")
    message_label.setWordWrap(True)
    message_layout.addWidget(message_label)
    layout.addWidget(message_panel)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    confirm_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
    confirm_button.setObjectName("primaryButton")
    confirm_button.setText("확인")
    buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons, alignment=Qt.AlignmentFlag.AlignRight)

    dialog.exec()
