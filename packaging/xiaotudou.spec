# -*- mode: python ; coding: utf-8 -*-
"""小土豆 Windows 桌面版 PyInstaller 打包配置（onedir 模式）。

使用方法（在仓库根目录执行）：
    pyinstaller --clean --noconfirm packaging/xiaotudou.spec
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821
ENTRY_SCRIPT = ROOT / "packaging" / "entry.py"
ICON_PATH = ROOT / "packaging" / "icon.ico"
ASSETS_DIR = ROOT / "xiaotudou" / "assets"
SELECTORS_FILE = ROOT / "xiaotudou" / "automation" / "selectors.json"

if not ICON_PATH.is_file():
    raise FileNotFoundError(
        f"缺少程序图标文件：{ICON_PATH}。请先运行 python tools/make_icon.py 生成图标。"
    )

if not ASSETS_DIR.is_dir() or not (ASSETS_DIR / "icon.png").is_file():
    raise FileNotFoundError(
        f"缺少界面图标资源：{ASSETS_DIR / 'icon.png'}。请先运行 python tools/make_icon.py 生成图标。"
    )

if not SELECTORS_FILE.is_file():
    raise FileNotFoundError(
        f"缺少页面选择器配置：{SELECTORS_FILE}。"
        "请确认自动化模块已合入，或在本地自测时放置临时占位文件。"
    )

datas: list[tuple[str, str]] = [
    (str(SELECTORS_FILE), "xiaotudou/automation"),
    (str(ASSETS_DIR), "xiaotudou/assets"),
]

# 显式收集 Playwright driver（不含浏览器内核，程序通过本机 Chrome / Edge 运行）
datas += collect_data_files("playwright", includes=["driver/**"])

# A（界面）与 B（自动化）模块按需延迟导入，显式声明以防漏打
hiddenimports = [
    "xiaotudou.ui.app",
    "xiaotudou.automation.playwright_service",
]

# 排除用不到的大型 PySide6 子模块和开发工具，减小安装包体积
excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtQml",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSql",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtNetworkAuth",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtTextToSpeech",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PIL",
    "pytest",
    "pytestqt",
    "ruff",
    "tkinter",
]

# 兜底过滤：防止 PySide6 hook 误带出超大未使用 Qt 模块动态库
_DROP_QT_PREFIXES = (
    "qt6webengine",
    "qt6quick",
    "qt6qml",
    "qt6multimedia",
    "qt63d",
    "qt6pdf",
    "qt6charts",
    "qt6datavisualization",
    "qt6graphs",
    "qt6designer",
    "qt6bluetooth",
    "qt6location",
    "qt6positioning",
    "qt6sensors",
    "qt6serialport",
    "qt6sql",
    "qt6texttospeech",
    "qt6websockets",
    "qt6webchannel",
)


def _keep_entry(entry: tuple[str, str, str]) -> bool:
    name_lower = Path(entry[0]).name.lower()
    return not name_lower.startswith(_DROP_QT_PREFIXES)


a = Analysis(  # noqa: F821
    [str(ENTRY_SCRIPT)],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

a.binaries = [item for item in a.binaries if _keep_entry(item)]
a.datas = [item for item in a.datas if _keep_entry(item)]

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="小土豆",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH),
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="小土豆",
)
