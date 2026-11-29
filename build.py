# -*- coding: utf-8 -*-
"""一键构建脚本：打包两个 exe 并组装绿色便携版目录 + zip。

用法: python build.py
"""
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT.parent / "dist"
WORK_DIR = ROOT.parent / "build"
VERSION = "1.2.0"
APP_NAME = "卫戍协议概率参谋"
TOOL_NAME = "ROI标定工具"
OUT_DIR = ROOT.parent / f"可可玩卫戍协议_v{VERSION}_绿色便携版"


def run(cmd):
    print(">>", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)


def main():
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)

    # 显式指定输出目录，避免 cwd 差异导致产物落到错误位置
    common = ["--distpath", str(DIST_DIR), "--workpath", str(WORK_DIR),
              "--specpath", str(ROOT)]
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--windowed", "--name", APP_NAME, "--paths", ".",
         "--collect-all", "rapidocr_onnxruntime", *common, "main.py"])
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--name", TOOL_NAME, "--paths", ".", *common, "calibrate_roi.py"])

    main_dist = ROOT.parent / "dist" / APP_NAME
    tool_dist = ROOT.parent / "dist" / TOOL_NAME

    # 主程序作为基准目录；标定工具只取 exe，依赖并入共享 _internal
    shutil.copytree(main_dist, OUT_DIR)
    shutil.copy2(tool_dist / f"{TOOL_NAME}.exe", OUT_DIR / f"{TOOL_NAME}.exe")

    # 把标定工具 _internal 中基准目录缺失的文件补进去
    src_internal = tool_dist / "_internal"
    dst_internal = OUT_DIR / "_internal"
    added = 0
    for path in src_internal.rglob("*"):
        if path.is_file():
            rel = path.relative_to(src_internal)
            target = dst_internal / rel
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
                added += 1
    print(f"补入标定工具独有依赖文件: {added} 个")

    # 干净的配置目录（不带运行时生成的 roi_config/stats/模板）
    (OUT_DIR / "config").mkdir(exist_ok=True)
    for name in ("default_roi.json", "strategy_rules.json", "settings.json"):
        shutil.copy2(ROOT / "config" / name, OUT_DIR / "config" / name)
    shutil.copy2(ROOT / "使用说明.txt", OUT_DIR / "使用说明.txt")

    # 打 zip（不能用 with_suffix：目录名里的 v1.1.0 会被误当后缀截断）
    zip_path = OUT_DIR.parent / (OUT_DIR.name + ".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in OUT_DIR.rglob("*"):
            zf.write(path, path.relative_to(OUT_DIR.parent))
    size_mb = zip_path.stat().st_size / 1024 / 1024
    print(f"构建完成: {OUT_DIR}")
    print(f"压缩包: {zip_path} ({size_mb:.0f} MB)")


if __name__ == "__main__":
    main()
