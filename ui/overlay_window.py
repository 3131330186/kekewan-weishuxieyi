# -*- coding: utf-8 -*-
"""半透明、置顶、无边框、可拖动、可收起/展开的卫戍协议策略悬浮窗。"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout,
                               QLabel, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)


def _tier_color(score: int, banned: bool = False) -> str:
    if banned:
        return "#8C95A6"
    if score >= 75:
        return "#F5C451"
    if score >= 45:
        return "#52C478"
    return "#8C95A6"


class OverlayWindow(QWidget):
    """半透明、置顶、无边框、可拖动、可收起/展开的卫戍协议策略悬浮窗。"""

    simulate_requested = Signal()
    params_changed = Signal()
    apply_result_signal = Signal(list, dict, str)
    status_signal = Signal(str)
    stats_signal = Signal(str)
    reset_stats_requested = Signal()
    import_rules_requested = Signal()
    round_signal = Signal(int)

    def __init__(self, strategies: list[str], covenants: list[str]):
        super().__init__()
        self._drag_pos = None
        self._collapsed = False

        self.setWindowFlags(Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(320)
        self._build_ui(strategies, covenants)

        self.apply_result_signal.connect(self.update_results)
        self.status_signal.connect(self.set_status)
        self.stats_signal.connect(self.set_stats)
        self.round_signal.connect(self.set_round)
        self._move_to_corner()

    def _build_ui(self, strategies: list[str], covenants: list[str]):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.card = QFrame()
        self.card.setObjectName("card")
        self.card.setStyleSheet("""
            #card {
                background-color: rgba(18, 22, 30, 218);
                border: 1px solid rgba(255, 255, 255, 38);
                border-radius: 10px;
            }
            QLabel {
                color: #E6EAF2;
                font-family: "Microsoft YaHei UI", "SimHei", sans-serif;
                font-size: 12px;
            }
            QComboBox, QSpinBox {
                background-color: rgba(38, 45, 58, 220);
                color: #E6EAF2;
                border: 1px solid rgba(255, 255, 255, 35);
                border-radius: 4px;
                padding: 2px 6px;
                font-size: 11px;
            }
            QComboBox QAbstractItemView {
                background-color: #202632;
                color: #E6EAF2;
                selection-background-color: #3A4B68;
            }
            QCheckBox {
                color: #9AA6BA;
                font-size: 11px;
            }
            QPushButton {
                background-color: rgba(56, 68, 88, 210);
                color: #F0F4FA;
                border: 1px solid rgba(255, 255, 255, 35);
                border-radius: 5px;
                padding: 4px 8px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: rgba(78, 95, 122, 230);
            }
            """)
        outer.addWidget(self.card)

        root = QVBoxLayout(self.card)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)
        title_lbl = QLabel("卫戍协议 · 概率参谋")
        title_lbl.setStyleSheet("font-weight: bold; font-size: 13px; color: #F5C451;")
        header.addWidget(title_lbl)
        header.addStretch()

        import_btn = QPushButton("导入")
        import_btn.setFixedWidth(40)
        import_btn.setToolTip("导入别人分享的 strategy_rules.json 攻略配置")
        import_btn.clicked.connect(self.import_rules_requested.emit)
        header.addWidget(import_btn)

        self.toggle_btn = QPushButton("收起")
        self.toggle_btn.setFixedWidth(44)
        self.toggle_btn.clicked.connect(self._toggle_collapse)
        header.addWidget(self.toggle_btn)

        close_btn = QPushButton("×")
        close_btn.setFixedWidth(24)
        close_btn.clicked.connect(self.close)
        header.addWidget(close_btn)
        root.addLayout(header)

        self.body = QWidget()
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 2, 0, 0)
        body_layout.setSpacing(7)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(4)
        self.strategy_box = QComboBox()
        self.strategy_box.addItems(strategies or ["卫戍本能"])
        self.strategy_box.currentIndexChanged.connect(self.params_changed.emit)
        ctrl_row.addWidget(self.strategy_box, 3)

        self.ban_box = QComboBox()
        ban_items = ["无"] + [c for c in covenants if c and c != "无"]
        self.ban_box.addItems(list(dict.fromkeys(ban_items)))
        self.ban_box.currentIndexChanged.connect(self.params_changed.emit)
        ctrl_row.addWidget(self.ban_box, 2)

        self.round_spin = QSpinBox()
        self.round_spin.setRange(1, 15)
        self.round_spin.setValue(3)
        self.round_spin.setPrefix("R")
        self.round_spin.valueChanged.connect(self.params_changed.emit)
        ctrl_row.addWidget(self.round_spin, 1)
        body_layout.addLayout(ctrl_row)

        comp_title = QLabel("Top 2 推荐阵容")
        comp_title.setStyleSheet("color: #9AA6BA; font-size: 11px;")
        body_layout.addWidget(comp_title)

        self.comp_container = QVBoxLayout()
        self.comp_container.setSpacing(3)
        body_layout.addLayout(self.comp_container)

        action_title = QLabel("本回合操作倾向")
        action_title.setStyleSheet("color: #9AA6BA; font-size: 11px; margin-top: 2px;")
        body_layout.addWidget(action_title)

        self.action_label = QLabel("升本 --%  |  刷牌 --%  |  存钱 --%")
        self.action_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        body_layout.addWidget(self.action_label)

        card_title = QLabel("商店抓牌推荐")
        card_title.setStyleSheet("color: #9AA6BA; font-size: 11px; margin-top: 2px;")
        body_layout.addWidget(card_title)

        self.card_container = QVBoxLayout()
        self.card_container.setSpacing(3)
        body_layout.addLayout(self.card_container)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(6)
        self.stats_label = QLabel("第0轮刷新 | 统计中（自动记录每次刷新见过的干员）")
        self.stats_label.setStyleSheet("color: #8C95A6; font-size: 10px;")
        self.stats_label.setWordWrap(True)
        stats_row.addWidget(self.stats_label, 1)
        self.stats_reset_btn = QPushButton("清零")
        self.stats_reset_btn.setFixedWidth(40)
        self.stats_reset_btn.clicked.connect(self.reset_stats_requested.emit)
        stats_row.addWidget(self.stats_reset_btn)
        body_layout.addLayout(stats_row)

        # 状态栏独立成行，长文本不再挤压按钮
        self.status_label = QLabel("就绪 (点击刷新 / F2 / 自动轮询)")
        self.status_label.setStyleSheet("color: #8C95A6; font-size: 11px;")
        self.status_label.setWordWrap(True)
        body_layout.addWidget(self.status_label)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.auto_check = QCheckBox("自动")
        self.auto_check.setChecked(True)
        self.auto_check.setToolTip("自动识别：商店画面变化时无需点击刷新即可更新")
        self.auto_check.toggled.connect(lambda *_: self.params_changed.emit())
        footer.addWidget(self.auto_check)
        footer.addStretch()

        self.sim_btn = QPushButton("模拟刷新")
        self.sim_btn.clicked.connect(self.simulate_requested.emit)
        footer.addWidget(self.sim_btn)
        body_layout.addLayout(footer)

        root.addWidget(self.body)

    def _move_to_corner(self):
        screen = QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(geo.right() - self.width() - 24, geo.top() + 24)

    def _toggle_collapse(self):
        self._collapsed = not self._collapsed
        self.body.setVisible(not self._collapsed)
        self.toggle_btn.setText("展开" if self._collapsed else "收起")
        self.adjustSize()

    def reload_items(self, strategies: list[str], covenants: list[str]):
        """导入新配置后刷新下拉选项（不触发 params_changed 风暴）。"""
        self.strategy_box.blockSignals(True)
        self.strategy_box.clear()
        self.strategy_box.addItems(strategies or ["卫戍本能"])
        self.strategy_box.blockSignals(False)
        self.ban_box.blockSignals(True)
        self.ban_box.clear()
        ban_items = ["无"] + [c for c in covenants if c and c != "无"]
        self.ban_box.addItems(list(dict.fromkeys(ban_items)))
        self.ban_box.blockSignals(False)
        self.adjustSize()

    def set_round(self, value: int):
        if 1 <= value <= 15 and self.round_spin.value() != value:
            self.round_spin.setValue(value)

    def get_params(self) -> dict:
        banned = self.ban_box.currentText()
        return {
            "strategy": self.strategy_box.currentText(),
            "banned": [] if banned == "无" else [banned],
            "round_num": self.round_spin.value(),
            "auto": self.auto_check.isChecked(),
        }

    def set_status(self, text: str):
        self.status_label.setText(text)

    def set_stats(self, text: str):
        self.stats_label.setText(text)

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def update_results(self, shop_ops: list[str], result: dict,
                       status_text: str = ""):
        if status_text:
            self.status_label.setText(status_text)

        self._clear_layout(self.comp_container)
        for comp in result.get("top_comps", []):
            score = comp["score"]
            banned = comp.get("banned", False)
            color = _tier_color(score, banned)
            suffix = " [被Ban]" if banned else ""
            lbl = QLabel(f"• {comp['name']}{suffix}  —  {score}%")
            lbl.setStyleSheet(f"color: {color}; font-weight: bold;")
            self.comp_container.addWidget(lbl)

        actions = result.get("actions", {})
        if actions:
            best_act = max(actions, key=actions.get)
            parts = []
            for act_name in ("升本", "刷牌", "存钱"):
                pct = actions.get(act_name, 0)
                if act_name == best_act:
                    c = "#F5C451"
                elif pct >= 30:
                    c = "#52C478"
                else:
                    c = "#8C95A6"
                parts.append(f'<span style="color:{c};">{act_name} {pct}%</span>')
            self.action_label.setText("  |  ".join(parts))

        self._clear_layout(self.card_container)
        card_recs = result.get("card_recs", [])
        if not card_recs:
            empty_lbl = QLabel("未识别到商店干员" if not shop_ops else "无推荐数据")
            empty_lbl.setStyleSheet("color: #8C95A6;")
            self.card_container.addWidget(empty_lbl)
        else:
            for rec in card_recs:
                color = _tier_color(rec["score"])
                row = QLabel(f"{rec['name']}  ·  {rec['score']}%  [{rec['reason']}]")
                row.setStyleSheet(f"color: {color};")
                self.card_container.addWidget(row)

        self.adjustSize()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = (event.globalPosition().toPoint()
                              - self.frameGeometry().topLeft())
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)
