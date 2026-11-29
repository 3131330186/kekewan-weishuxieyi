# -*- coding: utf-8 -*-
"""ROI 标定工具：框选商店区域与刷新按钮，保存相对坐标与按钮模板图。

通常不需要运行：主程序已内置默认 ROI。仅当默认识别不准时才使用本工具。
"""
import ctypes
import json
import sys
from pathlib import Path

import cv2

from core.window_tracker import capture_roi, get_window_rect

BASE_DIR = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent)


def _enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _to_ratio(box: tuple[int, int, int, int], img_w: int, img_h: int) -> list[float]:
    x, y, w, h = box
    return [round(x / img_w, 4), round(y / img_h, 4),
            round(w / img_w, 4), round(h / img_h, 4)]


def main():
    _enable_dpi_awareness()

    rect = get_window_rect("明日方舟")
    if rect is None:
        print("未找到包含 '明日方舟' 的可见游戏窗口，请先打开游戏并保持窗口非最小化。")
        return

    print(f"已定位游戏客户区: {rect}")
    img = capture_roi(rect, list((0.0, 0.0, 1.0, 1.0)))
    img_h, img_w = img.shape[:2]

    print("1/2 请在弹窗中框选【商店区域 shop_area】，按 ENTER 或 SPACE 确认（ESC 取消）。")
    win1 = "1/2 Select shop_area (ENTER to confirm)"
    shop_box = cv2.selectROI(win1, img, showCrosshair=True, fromCenter=False)
    cv2.destroyWindow(win1)
    if shop_box[2] <= 0 or shop_box[3] <= 0:
        print("未框选有效的 shop_area，已取消保存。")
        return

    print("2/3 请在弹窗中框选【刷新按钮 refresh_button】，按 ENTER 或 SPACE 确认（ESC 取消）。")
    win2 = "2/3 Select refresh_button (ENTER to confirm)"
    refresh_box = cv2.selectROI(win2, img, showCrosshair=True, fromCenter=False)
    cv2.destroyAllWindows()
    if refresh_box[2] <= 0 or refresh_box[3] <= 0:
        print("未框选有效的 refresh_button，已取消保存。")
        return

    print("3/3 （可选）框选【回合数区域 round_area】，按 ESC 跳过，ENTER 或 SPACE 确认。")
    win3 = "3/3 (Optional) round_area (ESC to skip)"
    round_box = cv2.selectROI(win3, img, showCrosshair=True, fromCenter=False)
    cv2.destroyAllWindows()

    roi_data = {
        "shop_area": _to_ratio(shop_box, img_w, img_h),
        "refresh_button": _to_ratio(refresh_box, img_w, img_h),
    }
    if round_box[2] > 0 and round_box[3] > 0:
        roi_data["round_area"] = _to_ratio(round_box, img_w, img_h)
        print("回合数区域已保存，主程序将自动识别回合数。")
    else:
        # 本次跳过时保留原有 round_area 配置
        try:
            old_path = BASE_DIR / "config" / "roi_config.json"
            if old_path.exists():
                old = json.loads(old_path.read_text(encoding="utf-8"))
                if old.get("round_area"):
                    roi_data["round_area"] = old["round_area"]
                    print("已跳过回合数区域，保留原有配置。")
        except Exception:
            pass

    # 保存刷新按钮模板图（带 4px 边距），主程序启动时用于自动精定位
    rx, ry, rw, rh = refresh_box
    pad = 4
    crop = img[max(0, ry - pad):ry + rh + pad, max(0, rx - pad):rx + rw + pad]
    try:
        tpl_dir = BASE_DIR / "config" / "templates"
        tpl_dir.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(tpl_dir / "refresh_btn.png"), crop)
        print("已保存刷新按钮模板 config/templates/refresh_btn.png（主程序将自动精定位）")
    except Exception as exc:
        print(f"保存按钮模板失败（不影响比例 ROI 使用）: {exc}")

    out_path = BASE_DIR / "config" / "roi_config.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(roi_data, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(f"标定完成！相对坐标已保存至: {out_path}")
    print(json.dumps(roi_data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    finally:
        if getattr(sys, "frozen", False):
            input("\n按回车键退出...")
