"""校验 PyInstaller 打包产物并生成 Windows 发布压缩包。

执行内容：
1. 运行 dist/小土豆/小土豆.exe --self-check 并验证退出码为 0。
2. 校验包内是否包含 Playwright driver、selectors.json 与 icon.png。
3. 将 packaging/使用说明.txt 复制到发布目录。
4. 生成 小土豆-<版本>-windows.zip（使用 UTF-8 编码，保留顶层“小土豆/”目录）。
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST_APP_DIR = ROOT / "dist" / "小土豆"
EXE_PATH = DIST_APP_DIR / "小土豆.exe"
README_TXT_SRC = ROOT / "packaging" / "使用说明.txt"


def read_package_version() -> str:
    """从 xiaotudou/__init__.py 读取版本号（形如 v0.1.0）。"""
    init_file = ROOT / "xiaotudou" / "__init__.py"
    text = init_file.read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', text)
    if not match:
        raise RuntimeError(f"无法从 {init_file} 解析版本号。")
    ver = match.group(1).strip()
    return ver if ver.startswith("v") else f"v{ver}"


def run_self_check(exe_path: Path) -> None:
    """运行打包后可执行文件的 --self-check 冒烟测试。"""
    if not exe_path.is_file():
        raise FileNotFoundError(f"未找到打包后的可执行文件：{exe_path}")

    with tempfile.TemporaryDirectory(prefix="xiaotudou-selfcheck-") as tmp_dir:
        env = os.environ.copy()
        env["XIAOTUDOU_DATA_DIR"] = tmp_dir
        env.setdefault("QT_QPA_PLATFORM", "offscreen")

        result = subprocess.run(
            [str(exe_path), "--self-check"],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

        log_file = Path(tmp_dir) / "logs" / "xiaotudou.log"
        log_text = log_file.read_text(encoding="utf-8", errors="replace") if log_file.is_file() else ""

        if result.returncode != 0:
            details = [
                f"--self-check 失败，退出码：{result.returncode}",
                f"stdout: {result.stdout.strip()}",
                f"stderr: {result.stderr.strip()}",
                f"日志内容：\n{log_text.strip()}",
            ]
            raise RuntimeError("\n".join(details))

        print(f"--self-check 通过（退出码 0）。日志摘要：{log_text.strip()}")


def verify_bundle_contents(app_dir: Path) -> None:
    """校验打包目录内必须包含的关键资源文件。"""
    internal_dir = app_dir / "_internal"
    base_dir = internal_dir if internal_dir.is_dir() else app_dir

    selectors = base_dir / "xiaotudou" / "automation" / "selectors.json"
    icon_png = base_dir / "xiaotudou" / "assets" / "icon.png"
    driver_dir = base_dir / "playwright" / "driver"

    missing: list[str] = []
    if not selectors.is_file():
        missing.append(str(selectors))
    if not icon_png.is_file():
        missing.append(str(icon_png))
    if not driver_dir.is_dir() or not any(driver_dir.iterdir()):
        missing.append(str(driver_dir))

    if missing:
        raise FileNotFoundError("打包产物缺少必要文件：\n" + "\n".join(f"  - {m}" for m in missing))

    driver_files = list(driver_dir.rglob("*"))
    print(
        f"产物校验通过：selectors.json、icon.png 与 playwright/driver（共 {len(driver_files)} 项）均已打入。"
    )


def build_zip(app_dir: Path, version: str, out_dir: Path) -> Path:
    """将打包目录与使用说明打成发布 zip 文件。"""
    if not README_TXT_SRC.is_file():
        raise FileNotFoundError(f"缺少使用说明文件：{README_TXT_SRC}")

    # 写入带 UTF-8 BOM 的副本，确保旧版 Windows 记事本打开不乱码
    readme_text = README_TXT_SRC.read_text(encoding="utf-8")
    (app_dir / "使用说明.txt").write_text(readme_text, encoding="utf-8-sig")

    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"小土豆-{version}-windows.zip"
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(app_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path("小土豆") / file_path.relative_to(app_dir)
                zf.write(file_path, arcname=arcname.as_posix())

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"已生成发布包：{zip_path}（{size_mb:.2f} MB）")
    return zip_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验小土豆打包产物并生成发布 zip")
    parser.add_argument("--version", default="", help="发布版本号（如 v0.1.0），留空则自动读取代码版本")
    parser.add_argument(
        "--output-dir",
        default=str(ROOT / "dist"),
        help="输出 zip 所在目录（默认 dist/）",
    )
    parser.add_argument("--skip-self-check", action="store_true", help="跳过 --self-check（仅调试用）")
    args = parser.parse_args(argv)

    version = args.version.strip() or read_package_version()
    verify_bundle_contents(DIST_APP_DIR)
    if not args.skip_self_check:
        run_self_check(EXE_PATH)
    zip_path = build_zip(DIST_APP_DIR, version, Path(args.output_dir))

    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a", encoding="utf-8") as fh:
            fh.write(f"version={version}\n")
            fh.write(f"zip_path={zip_path}\n")
            fh.write(f"zip_name={zip_path.name}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
