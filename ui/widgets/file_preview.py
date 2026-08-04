"""文件预览对话框

对应设计文档"文件预览与排除规则":
  - 在执行删除前预览待清理文件列表。
  - 支持按路径/类型排除(通过勾选或规则编辑)。

本对话框展示文件列表,并提供"排除选中"操作回调。
"""

from PyQt5.QtWidgets import (QDialog, QListWidget, QListWidgetItem, QPushButton,
                             QVBoxLayout, QHBoxLayout, QLabel)


class FilePreviewDialog(QDialog):
    """展示待清理文件列表,允许用户排除选中项。"""

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.setWindowTitle("文件预览 / 排除")
        self.setMinimumSize(680, 480)
        self.excluded = set()

        self.list_widget = QListWidget()
        for it in items:
            text = f"{getattr(it, 'path', it)}  [{getattr(it, 'size', 0)} 字节]"
            item = QListWidgetItem(text)
            item.setFlags(item.flags() | 0x0001)  # ItemIsUserCheckable 兼容
            item.setCheckState(0)  # Unchecked
            self.list_widget.addItem(item)

        self.info_label = QLabel(f"共 {len(items)} 项,勾选以排除")

        self.exclude_btn = QPushButton("排除选中")
        self.exclude_btn.clicked.connect(self._on_exclude)
        self.ok_btn = QPushButton("确认")
        self.ok_btn.clicked.connect(self.accept)

        btn_layout = QHBoxLayout()
        btn_layout.addWidget(self.exclude_btn)
        btn_layout.addStretch(1)
        btn_layout.addWidget(self.ok_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(self.info_label)
        layout.addWidget(self.list_widget)
        layout.addLayout(btn_layout)

    def _on_exclude(self):
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.checkState() == 2:  # Checked
                self.excluded.add(item.text().split("  [")[0])
        self.info_label.setText(f"已标记排除 {len(self.excluded)} 项")

    def get_excluded(self):
        return list(self.excluded)
