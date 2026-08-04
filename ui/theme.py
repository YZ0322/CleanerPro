"""全局 UI 主题(QSS 样式 + 调色板常量)

设计原则(参考 TDesign 浅色设计语言):
  - 单一来源:所有颜色、字号、圆角、间距都集中在本文件。
  - 浅色、专业、克制:
      · 页面底为柔和浅灰 PAGE_BG(#F3F3F3),内容卡片为纯白,靠"白底 + 1px 浅边框
        + 轻阴影感"形成层次,告别纯灰线分隔。
      · 主色蓝 PRIMARY(#0052D9 系),成功/警告/危险使用 TDesign 语义色。
      · 文本主色 #1D2129、次要 #5E6573,边框 #E7E7E7。
  - 侧边栏采用中性深色导航灰(#1D2129),比近纯黑更柔和,降低"深黑 + 纯白"
    的刺眼强对比。
  - 圆角 8px(卡片)/6px(控件),充足留白(卡片内边距 20px,分组间距 14~16px),
    按钮统一 hover/press 过渡。
  - 仅依赖 PyQt5,不引入额外资源。
  - 通过 apply_theme(app) 在 main_window 启动时一次性挂载到 QApplication。
"""

# ============== 调色板常量(供代码逻辑使用,如饼图/状态色/硬编码对齐) ==============

# 主色蓝(TDesign)
PRIMARY = "#0052D9"
PRIMARY_DARK = "#003CAB"
PRIMARY_LIGHT = "#EAF1FF"
PRIMARY_HOVER = "#0046BE"

# 页面 / 卡片 / 侧边栏
PAGE_BG = "#F3F3F3"          # 内容区柔和浅灰底
CARD_BG = "#FFFFFF"          # 卡片纯白
SIDEBAR_BG = "#1D2129"       # 中性深色导航灰(柔和,不刺眼)
SIDEBAR_BG_HOVER = "#2A2E36"  # 导航项 hover/checked 背景
SIDEBAR_DIVIDER = "#313640"   # brand 与导航分隔线

# 语义色(TDesign)
SUCCESS = "#00A870"
WARNING = "#ED7B2F"
DANGER = "#D54941"
DANGER_DARK = "#B93A2E"

# 文本灰阶
TEXT_PRIMARY = "#1D2129"     # 主文本
TEXT_SECONDARY = "#5E6573"   # 次要文本
TEXT_INVERTED = "#FFFFFF"    # 深色背景上的文本

# 边框 / 分隔 / 浅填充
BORDER = "#E7E7E7"           # 主边框
BORDER_STRONG = "#DCDCDC"
FILL_HOVER = "#F2F2F2"       # 控件 hover 浅灰
FILL_PRESS = "#E7E7E7"       # 控件 press
FILL_DISABLED = "#F3F3F3"     # 控件禁用底

# 兼容旧调用的别名(部分面板/逻辑仍引用 GRAY_*)
GRAY_50 = PAGE_BG
GRAY_100 = "#E8E8E8"
GRAY_200 = BORDER
GRAY_300 = "#DCDCDC"
GRAY_400 = "#C0C0C0"
GRAY_500 = TEXT_SECONDARY
GRAY_600 = "#4B5159"
GRAY_700 = "#3A3F47"
GRAY_900 = TEXT_PRIMARY

# ============== QSS ==============

QSS = f"""
/* ---------- 全局 ---------- */
QWidget {{
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
    font-size: 14px;
    color: {TEXT_PRIMARY};
    background: {PAGE_BG};
}}
QWidget#MainArea, QWidget#Card, QWidget#StatCard {{
    background: {CARD_BG};
}}

/* 左侧导航容器 */
QFrame#Sidebar {{
    background: {SIDEBAR_BG};
    border: none;
}}
QFrame#Sidebar QLabel {{
    color: {TEXT_INVERTED};
}}
QFrame#Sidebar QLabel#Brand {{
    font-size: 17px;
    font-weight: 700;
    padding: 22px 20px 18px 20px;
    color: {TEXT_INVERTED};
    border-bottom: 1px solid {SIDEBAR_DIVIDER};
    background: {SIDEBAR_BG};
}}
/* 导航按钮:扁平 + 左侧高亮条 + 柔和 hover */
QPushButton#NavButton {{
    background: transparent;
    color: #B6BBc2;
    text-align: left;
    padding: 13px 20px 13px 28px;
    border: none;
    border-left: 3px solid transparent;
    font-size: 14px;
    border-radius: 0;
}}
QPushButton#NavButton:hover {{
    background: {SIDEBAR_BG_HOVER};
    color: {TEXT_INVERTED};
}}
QPushButton#NavButton:checked {{
    background: {SIDEBAR_BG_HOVER};
    color: {TEXT_INVERTED};
    border-left: 3px solid {PRIMARY};
    font-weight: 600;
}}

/* ---------- 卡片容器 ---------- */
QFrame#Card {{
    background: {CARD_BG};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#CardTitle {{
    background: {CARD_BG};
    border: none;
    border-bottom: 1px solid {BORDER};
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 16px 20px;
}}
QLabel#CardTitle {{
    font-size: 15px;
    font-weight: 600;
    color: {TEXT_PRIMARY};
}}

/* ---------- 按钮 ---------- */
QPushButton {{
    background: {CARD_BG};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 7px 16px;
    min-height: 18px;
    font-size: 14px;
}}
QPushButton:hover {{
    background: {FILL_HOVER};
    border-color: {GRAY_400};
}}
QPushButton:pressed {{
    background: {FILL_PRESS};
}}
QPushButton:disabled {{
    background: {FILL_DISABLED};
    color: {GRAY_400};
    border-color: {BORDER};
}}

QPushButton[objectName="Primary"] {{
    background: {PRIMARY};
    color: {TEXT_INVERTED};
    border: 1px solid {PRIMARY_DARK};
    font-weight: 600;
}}
QPushButton[objectName="Primary"]:hover {{
    background: {PRIMARY_HOVER};
    border-color: {PRIMARY_HOVER};
}}
QPushButton[objectName="Primary"]:pressed {{
    background: {PRIMARY_DARK};
    border-color: {PRIMARY_DARK};
}}

QPushButton[objectName="Danger"] {{
    background: {DANGER};
    color: {TEXT_INVERTED};
    border: 1px solid {DANGER_DARK};
    font-weight: 600;
}}
QPushButton[objectName="Danger"]:hover {{
    background: {DANGER_DARK};
    border-color: {DANGER_DARK};
}}

QPushButton[objectName="Warn"] {{
    background: {WARNING};
    color: {TEXT_INVERTED};
    border: 1px solid #C9641A;
    font-weight: 600;
}}
QPushButton[objectName="Warn"]:hover {{
    background: #C9641A;
    border-color: #C9641A;
}}

QPushButton[objectName="Ghost"] {{
    background: transparent;
    border: 1px solid transparent;
    color: {TEXT_SECONDARY};
}}
QPushButton[objectName="Ghost"]:hover {{
    background: {FILL_HOVER};
    color: {TEXT_PRIMARY};
}}

/* 分类勾选 toggle 按钮(扫描面板顶部那排) */
QPushButton[objectName="Cat"] {{
    background: {CARD_BG};
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 16px;
    padding: 6px 14px;
    min-height: 20px;
    font-size: 13px;
}}
QPushButton[objectName="Cat"]:checked {{
    background: {PRIMARY_LIGHT};
    color: {PRIMARY_DARK};
    border-color: {PRIMARY};
    font-weight: 600;
}}

/* ---------- 输入控件 ---------- */
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{
    background: {CARD_BG};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 7px 11px;
    selection-background-color: {PRIMARY};
    font-size: 14px;
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus,
QSpinBox:focus {{
    border-color: {PRIMARY};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background: {CARD_BG};
    border: 1px solid {BORDER};
    selection-background-color: {PRIMARY_LIGHT};
    selection-color: {PRIMARY_DARK};
}}

/* ---------- 列表/树/表 ---------- */
QTreeWidget, QTableWidget, QListWidget {{
    background: {CARD_BG};
    border: 1px solid {BORDER};
    border-radius: 8px;
    alternate-background-color: #FAFBFC;
    gridline-color: {BORDER};
    font-size: 13px;
}}
QTreeWidget::item, QTableWidget::item, QListWidget::item {{
    padding: 6px 8px;
    min-height: 26px;
}}
QTreeWidget::item:hover, QTableWidget::item:hover, QListWidget::item:hover {{
    background: {FILL_HOVER};
}}
QTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {{
    background: {PRIMARY_LIGHT};
    color: {PRIMARY_DARK};
}}
QHeaderView::section {{
    background: #FAFBFC;
    color: {TEXT_SECONDARY};
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid {BORDER};
    border-right: 1px solid {BORDER};
    font-weight: 600;
    font-size: 13px;
}}

/* ---------- 进度条 ---------- */
QProgressBar {{
    background: {BORDER};
    border: none;
    border-radius: 6px;
    text-align: center;
    color: {TEXT_PRIMARY};
    min-height: 16px;
    font-size: 13px;
}}
QProgressBar::chunk {{
    background: {PRIMARY};
    border-radius: 6px;
}}

/* ---------- 状态卡片(进度对话框内 4 卡片) ---------- */
QFrame#StatCard {{
    background: {CARD_BG};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QLabel#StatLabel {{
    color: {TEXT_SECONDARY};
    font-size: 12px;
    font-weight: 600;
}}
QLabel#StatValue {{
    color: {TEXT_PRIMARY};
    font-size: 19px;
    font-weight: 700;
}}
QLabel#StatValueOk {{ color: {SUCCESS}; }}
QLabel#StatValueDanger {{ color: {DANGER}; }}
QLabel#ProgressPct {{ color: {TEXT_PRIMARY}; font-weight: 700; font-size: 16px; }}
QLabel#ProgressLabel {{ color: {TEXT_PRIMARY}; font-size: 14px; font-weight: 600; }}

/* 扫描日志框(等宽) */
QPlainTextEdit#ScanLog {{
    background: #FBFBFB;
    border: 1px solid {BORDER};
    border-radius: 6px;
    color: {TEXT_SECONDARY};
}}

/* ---------- 对话框/状态 ---------- */
QStatusBar {{
    background: {CARD_BG};
    color: {TEXT_SECONDARY};
    border-top: 1px solid {BORDER};
    padding: 4px 10px;
}}
QToolTip {{
    background: {SIDEBAR_BG};
    color: {TEXT_INVERTED};
    border: 1px solid {SIDEBAR_BG_HOVER};
    padding: 5px 9px;
    border-radius: 4px;
}}

/* ---------- 滚动条 ---------- */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
}}
QScrollBar::handle:vertical {{
    background: #CDD0D6;
    border-radius: 5px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: #B8BCC4;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}

/* ---------- 复选框 ---------- */
QCheckBox {{
    spacing: 8px;
    color: {TEXT_PRIMARY};
    font-size: 14px;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border: 1px solid {BORDER_STRONG};
    border-radius: 4px;
    background: {CARD_BG};
}}
QCheckBox::indicator:checked {{
    background: {PRIMARY};
    border-color: {PRIMARY_DARK};
}}
QCheckBox::indicator:unchecked:hover {{
    border-color: {PRIMARY};
}}

/* ---------- 标签(通用信息文本) ---------- */
QLabel {{
    color: {TEXT_PRIMARY};
}}
"""

# ============== 主窗引用的派生常量 ==============
MODE_BADGE_SIM_BG = "#FFF3E0"
MODE_BADGE_SIM_FG = "#C9641A"
MODE_BADGE_REAL_BG = PRIMARY_LIGHT
MODE_BADGE_REAL_FG = PRIMARY_DARK
TOPBAR_BORDER = BORDER


def apply_theme(app) -> None:
    """挂载全局主题到 QApplication。"""
    app.setStyleSheet(QSS)
