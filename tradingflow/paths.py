"""运行时路径解析与首次启动模板铺设。

原则：**配置模板与程序本体分离**。

* 源码 / 绿色版：模板位于资源目录的 ``config/``；首次启动复制到运行数据目录，
  之后只读写数据目录里的副本，升级程序不会覆盖用户参数。
* 安装版：默认数据目录为 ``%LOCALAPPDATA%\\TradingFlow``（不写 Program Files）；
  也可用 ``--portable`` 或数据目录旁的 ``.portable`` 标记启用便携模式。
* 所有运行期产物（日志、方案、回测结果、插件、因子库、导出文件等）都在数据目录内。
"""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


def _source_root() -> Path:
    # tradingflow/paths.py → 项目根目录
    return Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class AppPaths:
    resource_root: Path   # 打包后为 _MEIPASS；源码为项目根
    app_dir: Path         # exe 所在目录；源码为项目根
    data_dir: Path        # 可写数据目录
    config_dir: Path
    templates_dir: Path
    schemes_dir: Path
    logs_dir: Path
    library_dir: Path
    results_dir: Path
    exports_dir: Path
    plugins_dir: Path
    docs_dir: Path
    examples_dir: Path
    assets_dir: Path
    portable: bool = False

    def to_public_dict(self) -> dict:
        """给 UI / 诊断用的路径（绝不含密钥）。"""
        return {
            "data_dir": str(self.data_dir),
            "config_dir": str(self.config_dir),
            "logs_dir": str(self.logs_dir),
            "schemes_dir": str(self.schemes_dir),
            "plugins_dir": str(self.plugins_dir),
            "exports_dir": str(self.exports_dir),
            "portable": self.portable,
        }


def resolve_paths(
    data_dir: Optional[str] = None,
    *,
    portable: bool = False,
    frozen: Optional[bool] = None,
) -> AppPaths:
    """解析全部路径；不主动创建目录（bootstrap_runtime 负责）。"""
    source = _source_root()
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    resource_root = Path(getattr(sys, "_MEIPASS", str(source))) if is_frozen else source
    app_dir = Path(sys.executable).resolve().parent if is_frozen else source

    # 兼容旧版本环境变量；新名称优先，旧名称仅作迁移回退。
    env_dir = os.environ.get("TRADINGFLOW_DATA_DIR") or os.environ.get("POLARIS_DATA_DIR")
    env_portable = os.environ.get("TRADINGFLOW_PORTABLE", "").strip().lower() in ("1", "true", "yes")
    if not env_portable:
        env_portable = os.environ.get("POLARIS_PORTABLE", "").strip().lower() in ("1", "true", "yes")
    portable_flag = portable or env_portable or (app_dir / ".portable").exists()

    if data_dir:
        resolved_data = Path(data_dir).expanduser().resolve()
        used_portable = portable or env_portable
    elif portable_flag:
        resolved_data = app_dir / "data"
        used_portable = True
    elif is_frozen:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
        resolved_data = Path(base) / "TradingFlow"
        # 已安装旧版的用户：新目录不存在时继续使用旧数据目录，避免升级后配置/方案/日志丢失。
        legacy_data = Path(base) / "PolarisQuant"
        if not resolved_data.exists() and legacy_data.exists():
            resolved_data = legacy_data
        used_portable = False
    else:
        resolved_data = source / "var"
        used_portable = False

    return AppPaths(
        resource_root=resource_root,
        app_dir=app_dir,
        data_dir=resolved_data,
        config_dir=resolved_data / "config",
        templates_dir=resource_root / "config",
        schemes_dir=resolved_data / "config" / "schemes",
        logs_dir=resolved_data / "logs",
        library_dir=resolved_data / "factor_library",
        results_dir=resolved_data / "factor_library" / "results",
        exports_dir=resolved_data / "exports",
        plugins_dir=resolved_data / "plugins",
        docs_dir=resource_root / "docs",
        examples_dir=resource_root / "examples",
        assets_dir=resource_root / "assets",
        portable=used_portable,
    )


def bootstrap_runtime(paths: AppPaths) -> dict:
    """创建运行目录并把默认配置模板复制到数据目录（只补缺，不覆盖）。"""
    for directory in (
        paths.data_dir,
        paths.config_dir,
        paths.schemes_dir,
        paths.logs_dir,
        paths.library_dir,
        paths.results_dir,
        paths.exports_dir,
        paths.plugins_dir,
        paths.plugins_dir / "exchanges",
        paths.plugins_dir / "datasources",
        paths.plugins_dir / "indicators",
    ):
        directory.mkdir(parents=True, exist_ok=True)

    seeded = []
    templates = paths.templates_dir
    if templates.is_dir():
        for src in sorted(templates.rglob("*")):
            if not src.is_file():
                continue
            # 私密文件绝不从模板复制（模板里本来也不应存在）
            if src.name.startswith("secrets.local"):
                continue
            rel = src.relative_to(templates)
            dst = paths.config_dir / rel
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                seeded.append(str(rel))

    return {
        "data_dir": str(paths.data_dir),
        "config_dir": str(paths.config_dir),
        "seeded_files": seeded,
    }


def resolve_external_file(paths: AppPaths, relative: str) -> Optional[Path]:
    """解析外部指标脚本等相对路径；用户目录优先，其次随包资源。"""
    rel = Path(relative)
    if rel.is_absolute():
        return rel if rel.exists() else None
    candidates = [
        paths.plugins_dir / "indicators" / rel,
        paths.data_dir / rel,
        paths.resource_root / rel,
        paths.app_dir / rel,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    return None
