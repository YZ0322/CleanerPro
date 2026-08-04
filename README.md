# CleanerPro

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-blue" alt="Platform">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB" alt="Python">
  <img src="https://img.shields.io/badge/GUI-PyQt5-41CD52" alt="GUI">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
</p>

> 基于 Python 3 + PyQt5 的 Windows 系统盘(C 盘)清理工具。支持自主选择盘符后一键扫描并清理各类垃圾，兼顾易用性与安全性：管理员提权、模拟模式预览、回收站回滚、保护白名单、事务式迁移。

> 设计依据 `deep-research-report (2).md`（Windows 平台电脑清理软件设计文档）。

---

## ✨ 功能概览

| 模块 | 功能 | 优先级 |
| --- | --- | --- |
| 系统清理 | 临时文件 / 系统缓存 / Windows 更新残留 / 浏览器缓存 / 回收站，扫描结果预览与勾选清理 | 高 |
| 注册表清理 | 扫描无效注册表项（卸载残留 / 孤立键），删除前导出 `.reg` 备份 | 高 |
| 启动项管理 | 列出注册表 Run、启动文件夹启动项，支持启用 / 禁用 / 删除 | 高 |
| 磁盘分析 | 递归统计目录占用，定位大目录与“钉子户”文件 | 高 |
| 工具箱 | 大文件查找（>100MB）、重复文件（哈希）、微信 / QQ 缓存清理、AppData 迁移、软件搬家 | 中 |
| 计划任务 | 集成 Windows 任务计划，定时自动扫描清理 | 中 |
| 日志 / 回滚 | 按日期记录操作日志，清理清单归档，支持回收站回滚 | 中 |
| 设置 | 模拟模式、永久删除开关、排除规则编辑、自动更新检查 | 高 |

---

## 📸 界面预览

> 暂未提供截图。运行 `python main.py` 或启动打包后的 `CleanerPro.exe` 即可查看。欢迎 PR 补充截图。

---

## 🖥️ 环境要求

- **操作系统**：Windows 10 / 11（64 位）
- **Python**：3.10+（开发验证 3.13.6）
- **权限**：深度清理、注册表、迁移等需**管理员权限**。Windows 上若非管理员，程序启动时自动触发 UAC 提示；非 Windows 平台不触发提权（相关 Windows 专属模块会被安全跳过）。

---

## 🚀 快速开始

### 方式一：源码运行

```bash
# 1. 克隆仓库
git clone https://github.com/YZ0322/CleanerPro.git
cd CleanerPro/windows_cleaner

# 2. 创建虚拟环境（可选但推荐）
python -m venv .venv
.venv\Scripts\activate

# 3. 安装依赖
pip install -r requirements.txt

# 4. 运行（Windows 下首次会请求管理员权限）
python main.py
```

### 方式二：下载已打包的 exe

前往 [Releases](https://github.com/YZ0322/CleanerPro/releases) 下载 `CleanerPro.zip`，解压后**整个文件夹**一起保留，双击 `CleanerPro.exe` 即可（首次运行会请求 UAC 提权）。

> ⚠️ 不要只复制 `CleanerPro.exe` 单个文件——它依赖同目录下的 `_internal/`（运行库）与 `config/`（默认规则）。

---

## 🔒 安全设计

- **模拟模式**：默认开启，仅记录待删文件不实际删除；关闭前需二次确认。
- **回收站回滚**：默认使用 `send2trash` 将文件移至回收站，而非永久删除，便于恢复。
- **保护白名单**：预置 Windows 系统关键目录（`System32`、`WinSxS`、`Program Files` 等）与关键文件（`pagefile.sys` 等），任何匹配项跳过清理。
- **用户排除规则**：可在设置中按路径前缀 / 文件名通配 / 扩展名追加排除。
- **事务式迁移**：AppData 迁移 / 软件搬家采用“复制 → 验证 → 删源 → 建 junction”流程，避免中途中断损坏。
- **异常隔离**：单文件 / 单键失败仅记录日志并继续，不影响整体流程。

---

## 📦 打包为 exe

项目已提供 PyInstaller 配置（`build.spec`），产物为**单目录（onedir）**形态，数据目录（配置 / 日志 / 备份）放在 exe 同级，纯净绿色、可便携。

```bash
pip install pyinstaller
python -m PyInstaller build.spec --noconfirm
```

产物位于 `dist/CleanerPro/`：

```
dist/CleanerPro/
├── CleanerPro.exe      # 主程序（已嵌入管理员 manifest，启动请求 UAC）
├── _internal/          # 运行库（PyQt5 / win32 / 依赖）
└── config/             # 默认规则（首次运行由运行时钩子自动补齐）
```

说明：

- `core/app_paths.py` 统一了数据目录定位：源码运行用仓库根，打包后回退到 exe 同级目录，解决打包后找不到 `config/` 的问题。
- `build_runtime_hook.py` 在打包后首次运行时，将默认 `config/*.json` 从包内补齐到 exe 同级。
- 如需**单文件（onefile）**形态，将 `build.spec` 中的 `COLLECT` 改为单 `EXE`（合并 binaries/datas）即可，但启动会慢、且临时解压到 `%TEMP%`。
- 建议用 **NSIS / Inno Setup** 制作安装包，并对 exe 进行**数字签名**以防被误报为恶意软件。

---

## 🧪 测试

```bash
pip install pytest
pytest tests -q
```

测试聚焦纯逻辑（规则匹配、分类、大小统计、注册表键解析、重复文件哈希分组），**不触发任何真实系统删除**，可在非 Windows 环境运行。

---

## 🗂️ 项目结构

```
windows_cleaner/
├── main.py                  # 程序入口（UAC 提权 + 启动主窗口 + 应用主题）
├── requirements.txt         # 依赖声明
├── build.spec               # PyInstaller 打包配置（onedir + uac_admin）
├── build_runtime_hook.py    # 打包后默认配置补齐钩子
├── config/                  # 静态规则（json）
│   ├── junk_rules.json      # 垃圾项分类规则（目录/扩展名/文件名）
│   ├── exclude_default.json # 默认保护白名单与用户排除规则
│   └── settings.json        # 用户设置样例
├── core/                    # 纯业务逻辑（与 UI 解耦，可独立测试）
│   ├── app_paths.py         # 统一数据/资源目录定位（源码 & 打包兼容）
│   ├── uac.py / protect.py / logger.py / scan.py / clean.py
│   ├── registry.py / startup.py / diskusage.py / scheduler.py / recovery.py
│   └── duplicate.py / largefile.py / migrate.py / appdata_clean.py / updater.py
├── ui/                      # PyQt5 界面层
│   ├── main_window.py       # 左侧导航 + 右侧工作区 + 顶部栏 + 状态栏
│   ├── panels/              # 各功能面板
│   └── widgets/             # 进度对话框、文件预览对话框
└── tests/                   # pytest 纯逻辑测试（不触发真实删除）
```

---

## ⚙️ 配置与注意事项

- **模拟模式**默认开启，即使非管理员也可预览扫描结果（不真实删除）；真实清理、注册表、启动项、迁移等仍需管理员权限才能生效。
- 若拒绝 UAC 授权，程序会直接退出；如需使用，请重新运行并接受提权。
- `config/` 下的 `*.json` 规则随仓库内置，无需手动生成；若缺失，扫描 / 保护规则将回退为空，清理可能不准确。
- 自动更新默认仓库地址为占位 `owner/CleanerPro`，发布前请在 `core/updater.py` 的 `DEFAULT_API` / `CURRENT_VERSION` 中替换为真实 Releases 地址与版本号（占位下联网检查会安全返回“无更新”）。

---

## 🤝 贡献

欢迎 Issue 与 PR！

1. Fork 本仓库并创建特性分支：`git checkout -b feat/your-feature`
2. 提交改动：`git commit -m "feat: ..."`
3. 推送分支：`git push origin feat/your-feature`
4. 提交 Pull Request

请保持 `core/`（纯逻辑）与 `ui/`（界面）分层，新增逻辑尽量补 pytest 用例。

---

## 📄 许可证

本项目基于 [MIT License](LICENSE) 开源。

---

## ⚠️ 免责声明

本工具可删除系统文件与注册表项。**请在理解操作后果的前提下使用，重要数据请提前备份。** 作者不对因使用本工具造成的任何数据丢失或系统损坏承担责任。
