# -*- mode: python ; coding: utf-8 -*-
"""TradingFlow — PyInstaller onedir 打包配置（Python 3.9 / PyInstaller 6.11.1）。

构建入口（推荐，不要直接手敲 pyinstaller）：
    powershell -ExecutionPolicy Bypass -File scripts\\build_portable.ps1

产物：dist\\TradingFlow\\TradingFlow.exe + dist\\TradingFlow\\_internal\\
  * 窗口程序（console=False），图标 assets/tradingflow.ico，版本资源 packaging/version_info.txt
  * 原生桌面界面：PySide6 / Qt Widgets（桥接 + QPainter 自绘图表），不加载任何 Web 页面
  * _internal\\ 下带 config / docs / examples / assets（resource_root = sys._MEIPASS）
  * PySide6 的 Qt 运行库、平台插件（platforms\\qwindows.dll）、样式/图片插件等由
    PyInstaller 的 PySide6 hooks 自动收集到 _internal\\PySide6\\ 下（不再有 web/）
  * 不打包：tests、.tools、.venv、var、构建日志、真实密钥、用户数据
  * 注意：docs 中的内部契约与设计 brief（contracts.md / ui-brief.md）不随发行版分发
"""
import os
from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

# 绝不打进发行包的文件（真实密钥 / 用户本地配置 / 内部文档 / Python 缓存）
EXCLUDED_RELATIVE = {
    "docs/contracts.md",
    "docs/ui-brief.md",
}
EXCLUDED_NAMES = {"secrets.local.json", ".env", ".DS_Store", "Thumbs.db"}
EXCLUDED_EXTS = (".pyc", ".pyo", ".log", ".jsonl")


def _collect(folder):
    """遍历项目内的资源目录，返回 PyInstaller datas 列表 [(源绝对路径, 目标目录)]。"""
    base = os.path.join(ROOT, folder)
    out = []
    if not os.path.isdir(base):
        return out
    for dirpath, dirnames, filenames in os.walk(base):
        # 不递归进缓存/用户数据/测试目录；跳过编辑器临时目录（*.tmpdir）
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in ("__pycache__", ".pytest_cache", "node_modules", ".git", "var", "data")
            and not d.endswith(".tmpdir")
        )
        for filename in sorted(filenames):
            if filename in EXCLUDED_NAMES or filename.endswith(EXCLUDED_EXTS) or filename.endswith(".tmp"):
                continue
            if ".tmpdir" in filename:
                continue
            if filename.endswith(".local.json"):
                continue
            full = os.path.join(dirpath, filename)
            rel = os.path.relpath(full, base).replace("\\", "/")
            if ("%s/%s" % (folder, rel)) in EXCLUDED_RELATIVE:
                continue
            dest = "%s/%s" % (folder, os.path.dirname(rel).replace("\\", "/")) if os.path.dirname(rel) else folder
            dest = dest.rstrip("/")
            out.append((full, dest))
    return out


datas = []
# 旧 web/ 静态资源已随 Web 改版删除；原生界面资源 = config / docs / examples / assets。
for _folder in ("config", "docs", "examples", "assets"):
    datas.extend(_collect(_folder))
# v5.1 修复：社区指标库是模块旁的静态 JSON（tradingflow/indicators/community_library.json），
# PyInstaller 不会自动收集 .py 旁的数据文件。必须显式随包到
# _internal/tradingflow/indicators/community_library.json，否则打包后社区指标库为空
# （指标中心的社区库、因子公式页社区卡、FactorEditDialog 社区下拉全部不可用）。
_community_lib = os.path.join(ROOT, "tradingflow", "indicators", "community_library.json")
if not os.path.isfile(_community_lib):
    raise SystemExit("[tradingflow.spec] 缺少社区指标库：%s" % _community_lib)
datas.append((_community_lib, os.path.join("tradingflow", "indicators")))

# ---- hidden imports -------------------------------------------------------
hiddenimports = []
try:
    # 显式收集 tradingflow 全部子模块，保证 main.py 延迟导入（--indicator-worker、原生 UI 等）也被打进包
    hiddenimports += collect_submodules("tradingflow")
except Exception as exc:  # 收集失败不阻断构建，Analysis 仍会静态跟踪
    print("[tradingflow.spec] collect_submodules('tradingflow') failed:", exc)
try:
    # websockets 为可选依赖（OKX 公共 WS）；已安装则一并打包，未安装时应用会降级 REST
    hiddenimports += collect_submodules("websockets")
except Exception:
    pass
hiddenimports += ["tradingflow.indicators.worker"]
# 原生界面的 Qt 基础模块：显式声明，确保即使延迟导入也能触发对应 hooks 收集 Qt 库与插件。
hiddenimports += ["PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets"]

# ---- 排除项：精简体积 / 防止开发与测试依赖混入 ----------------------------
# 注意：PySide6 是运行时必需，不能排除！
# Qt Addons 只用 QtCore/QtGui/QtWidgets（QPainter 自绘图表），未使用的 Addons 逐一排除。
# 若后续原生界面引入新的 Qt 模块（如 QtSvg），必须同步从下面移除或改用 PyInstaller 自动收集。
_QT_UNUSED_ADDONS = [
    # WebEngine / 浏览器内核（旧 Web 版遗留，原生版绝不使用）
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebChannelQuick", "PySide6.QtWebSockets", "PySide6.QtWebView",
    # Qt3D / Quick / QML（3D 与声明式界面未使用）
    "PySide6.Qt3DAnimation", "PySide6.Qt3DCore", "PySide6.Qt3DExtras", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DRender",
    "PySide6.QtQml", "PySide6.QtQmlCore", "PySide6.QtQmlLocalStorage", "PySide6.QtQmlModels",
    "PySide6.QtQmlNetwork", "PySide6.QtQmlWorkerScript", "PySide6.QtQmlXmlListModel",
    "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQuickControls2", "PySide6.QtQuickWidgets",
    "PySide6.QtQuickTest", "PySide6.QtQuickTimeline", "PySide6.QtQuickVectorImage",
    # 其它未使用 Addons（图表用 QPainter 自绘，不依赖 QtCharts / QtGraphs）
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtGraphsWidgets",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtSpatialAudio",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtUiTools", "PySide6.QtXml",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning", "PySide6.QtLocation",
    "PySide6.QtSerialPort", "PySide6.QtSerialBus", "PySide6.QtRemoteObjects", "PySide6.QtSensors",
    "PySide6.QtScxml", "PySide6.QtStateMachine", "PySide6.QtTextToSpeech", "PySide6.QtHttpServer",
    "PySide6.QtNetworkAuth", "PySide6.QtAxContainer", "PySide6.QtDBus", "PySide6.QtConcurrent",
    "PySide6.QtPrintSupport", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
    "PySide6.QtSvg", "PySide6.QtSvgWidgets",
]

excludes = [
    "tkinter", "_tkinter", "tcl", "tk",
    "numpy", "pandas", "matplotlib", "scipy", "PIL", "Pillow", "cv2",
    "torch", "tensorflow", "PyQt5", "PyQt6", "wx",
    "pytest", "_pytest", "pluggy", "py", "iniconfig", "packaging",
    "PyInstaller", "setuptools", "pkg_resources", "pip", "wheel",
    "IPython", "notebook", "jupyter",
    "test", "unittest",
] + _QT_UNUSED_ADDONS

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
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

# ---- 裁剪 PyInstaller QtGui hook 自动带入的未用 Addons -------------------------
# PyInstaller 的 QtGui hook 会自动收集 platforms/styles/imageformats/... 以及
# imageformats/qpdf、qsvg、iconengines/qsvgicon、platforminputcontexts（虚拟键盘）、
# networkinformation/tls 等插件；这些插件会把 Qt6Pdf / Qt6Svg / Qt6Qml / Qt6Quick /
# Qt6VirtualKeyboard / Qt6OpenGL / Qt6Network 等 20+ MB 未用 Addons 连带拖入。
# 原生界面只用 QtCore/QtGui/QtWidgets + QPainter 自绘（无 OpenGL/QML/网络/虚拟键盘），
# 因此剔除未用插件及其专属 DLL，只保留 qwindows 平台插件、Windows 样式、常用图片格式
# 与中文 Qt 翻译；保留 opengl32sw.dll 以兼容无 GPU 驱动的远程桌面/虚拟机（软件 OpenGL 兜底）。
_QT_DROP_PREFIXES = (
    "pyside6/plugins/platforminputcontexts/",
    "pyside6/plugins/networkinformation/",
    "pyside6/plugins/tls/",
    "pyside6/plugins/generic/",
)
_QT_DROP_FILES = {
    "pyside6/plugins/imageformats/qpdf.dll",
    "pyside6/plugins/imageformats/qsvg.dll",
    "pyside6/plugins/iconengines/qsvgicon.dll",
    "pyside6/qt6svg.dll",
    "pyside6/qt6pdf.dll",
    "pyside6/qt6qml.dll",
    "pyside6/qt6qmlmeta.dll",
    "pyside6/qt6qmlmodels.dll",
    "pyside6/qt6qmlworkerscript.dll",
    "pyside6/qt6quick.dll",
    "pyside6/qt6virtualkeyboard.dll",
    "pyside6/qt6opengl.dll",
    "pyside6/qt6network.dll",
    "pyside6/qtnetwork.pyd",
}
_QT_KEEP_TRANSLATIONS = {"qtbase_zh_cn.qm", "qtbase_zh_tw.qm", "qt_help_zh_cn.qm", "qt_help_zh_tw.qm"}


def _qt_trim(entries):
    kept = []
    dropped = 0
    for entry in entries:
        dest = entry[0].replace("\\", "/").lower()
        drop = dest in _QT_DROP_FILES or any(dest.startswith(p) for p in _QT_DROP_PREFIXES)
        if dest.startswith("pyside6/translations/") and os.path.basename(dest) not in _QT_KEEP_TRANSLATIONS:
            drop = True
        if drop:
            dropped += 1
        else:
            kept.append(entry)
    return kept, dropped


_qt_bin_before, _qt_bin_dropped = len(a.binaries), 0
a.binaries, _qt_bin_dropped = _qt_trim(a.binaries)
a.datas, _qt_data_dropped = _qt_trim(a.datas)
print("[tradingflow.spec] Qt trim: binaries %d -> %d (dropped %d); datas dropped %d" % (
    _qt_bin_before, len(a.binaries), _qt_bin_dropped, _qt_data_dropped))

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TradingFlow",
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
    icon=os.path.join(ROOT, "assets", "tradingflow.ico"),
    version=os.path.join(ROOT, "packaging", "version_info.txt"),
    contents_directory="_internal",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="TradingFlow",
)
