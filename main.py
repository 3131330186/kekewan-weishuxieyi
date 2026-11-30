# -*- coding: utf-8 -*-
"""卫戍协议 · 概率参谋（可可玩版）

纯视觉安全版：仅截屏 + OCR 分析，不向游戏发送任何输入。
开箱即用：内置默认 ROI，启动后自动识别；识别异常时给出诊断提示。
"""
import ctypes
import json
import logging
import random
import re
import shutil
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from core.predictor import Predictor
from core.recognizer import Recognizer
from core.stats import SeenStats
from core.trigger import AutoPoller, TriggerManager
from core.window_tracker import (GAME_TITLE_KEYWORD, capture_roi,
                                 current_process_is_elevated,
                                 find_game_window_state, get_window_rect,
                                 list_visible_windows, locate_refresh_template,
                                 looks_black)
from ui.overlay_window import OverlayWindow

BASE_DIR = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent)
RULES_PATH = BASE_DIR / "config" / "strategy_rules.json"
ROI_PATH = BASE_DIR / "config" / "roi_config.json"
DEFAULT_ROI_PATH = BASE_DIR / "config" / "default_roi.json"
SETTINGS_PATH = BASE_DIR / "config" / "settings.json"
DEFAULT_SETTINGS = {"hotkey": "f2", "poll_interval": 1.2}

log = logging.getLogger("garrison")


def setup_logging() -> None:
    log_dir = BASE_DIR / "logs"
    try:
        log_dir.mkdir(exist_ok=True)
        handler = RotatingFileHandler(log_dir / "app.log", maxBytes=512 * 1024,
                                      backupCount=3, encoding="utf-8")
    except Exception:
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def acquire_single_instance() -> bool:
    """命名互斥体防双开；已在运行时返回 False。"""
    try:
        ctypes.windll.kernel32.CreateMutexW(
            None, False, "Global\\KeKeWanWeiShuXieYi_Mutex")
        return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True


def load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("读取配置失败 %s: %s", path, exc)
        return None


def to_corners(roi: list[float] | None) -> list[float] | None:
    """将标定文件保存的 [x, y, width, height] 转换为 [x1, y1, x2, y2] 角点比例。"""
    if not roi or len(roi) != 4:
        return None
    x, y, width, height = roi
    x1 = max(0.0, min(1.0, float(x)))
    y1 = max(0.0, min(1.0, float(y)))
    x2 = max(0.0, min(1.0, float(x) + float(width)))
    y2 = max(0.0, min(1.0, float(y) + float(height)))
    if x2 <= x1 or y2 <= y1:
        return None
    return [x1, y1, x2, y2]


def collect_operators(rules: dict) -> list[str]:
    ops = []
    for comp in rules.get("comps", []):
        for key in ("core_ops", "support_ops", "early_ops", "fallback_ops"):
            ops.extend(comp.get(key, []))
    return list(dict.fromkeys(ops))


def collect_choices(rules: dict) -> tuple[list[str], list[str]]:
    strategies = list(rules.get("strategies", []))
    covenants = list(rules.get("covenants", []))
    for comp in rules.get("comps", []):
        strategies.extend(comp.get("best_strategies", []))
        cov = comp.get("required_covenant", "")
        if cov:
            covenants.append(cov)
    return (list(dict.fromkeys(strategies)), list(dict.fromkeys(covenants)))


def main():
    setup_logging()

    if not acquire_single_instance():
        app = QApplication(sys.argv)
        QMessageBox.warning(None, "卫戍协议概率参谋",
                            "程序已在运行（找一下屏幕角落的悬浮窗），请勿重复启动。")
        sys.exit(0)

    rules = load_json(RULES_PATH)
    if not rules:
        print(f"配置文件不存在: {RULES_PATH}")
        sys.exit(1)
    settings = {**DEFAULT_SETTINGS, **(load_json(SETTINGS_PATH) or {})}
    hotkey = str(settings.get("hotkey", "f2")).lower()
    try:
        poll_interval = max(0.5, float(settings.get("poll_interval", 1.2)))
    except (TypeError, ValueError):
        poll_interval = 1.2
    log.info("启动 卫戍协议概率参谋 v1.2 base=%s hotkey=%s poll=%.1fs",
             BASE_DIR, hotkey, poll_interval)

    all_ops = collect_operators(rules)
    strategies, covenants = collect_choices(rules)

    app = QApplication(sys.argv)
    window = OverlayWindow(strategies, covenants)
    predictor = Predictor(rules)

    stats = SeenStats(BASE_DIR / "config" / "stats.json")

    last_shop_ops: list[str] = []
    last_recorded: tuple | None = None
    current_params = window.get_params()
    ocr_lock = threading.Lock()
    recognizer = None
    recognizer_lock = threading.Lock()
    model_ready = threading.Event()
    template_state = {"mtime": None, "ratio": None}  # 刷新按钮模板精定位
    last_snapshot_time = 0.0

    def current_roi_config() -> dict:
        cfg = load_json(ROI_PATH)
        if not cfg:
            cfg = load_json(DEFAULT_ROI_PATH)
        return cfg or {}

    def get_game_title(cfg: dict) -> str:
        return str(cfg.get("game_title") or GAME_TITLE_KEYWORD)

    def get_recognizer():
        nonlocal recognizer
        if model_ready.is_set():
            return recognizer
        with recognizer_lock:
            if recognizer is None:
                window.status_signal.emit("正在加载识别模型…")
                log.info("加载 RapidOCR 模型…")
                recognizer = Recognizer(all_ops)
                model_ready.set()
                log.info("识别模型就绪")
                window.status_signal.emit(
                    "识别模型就绪 (点击刷新 / F2 / 自动轮询均可触发)")
        return recognizer

    def run_prediction(shop_ops, status_text, record=True):
        nonlocal last_shop_ops, last_recorded
        last_shop_ops = list(shop_ops or [])
        try:
            if (record and last_shop_ops
                    and tuple(last_shop_ops) != last_recorded):
                stats.record_refresh(last_shop_ops)
                last_recorded = tuple(last_shop_ops)
                window.stats_signal.emit(stats.as_text())
            result = predictor.predict(current_params["strategy"],
                                       current_params["banned"],
                                       current_params["round_num"],
                                       last_shop_ops)
            window.apply_result_signal.emit(last_shop_ops, result, status_text)
        except Exception as exc:
            log.exception("run_prediction 失败")
            try:
                window.apply_result_signal.emit(
                    last_shop_ops,
                    {"top_comps": [], "actions": {}, "card_recs": []},
                    f"内部错误: {exc}")
            except Exception:
                pass

    def maybe_save_snapshot(img):
        nonlocal last_snapshot_time
        if img is None:
            return
        now = time.time()
        if now - last_snapshot_time < 10:
            return
        last_snapshot_time = now
        try:
            import cv2
            snap_dir = BASE_DIR / "logs" / "snapshot"
            snap_dir.mkdir(parents=True, exist_ok=True)
            name = time.strftime("%Y%m%d_%H%M%S") + "_shop.png"
            cv2.imwrite(str(snap_dir / name), img)
            log.warning("识别为空，已保存截图 logs/snapshot/%s", name)
            snaps = sorted(snap_dir.glob("*.png"))
            for old in snaps[:-20]:
                old.unlink(missing_ok=True)
        except Exception:
            pass

    def recognize_stable(rect, shop_roi):
        """连续识别至多 3 帧，相邻两帧一致即采纳（过滤刷新动画中间态）。

        返回 (干员名列表, 状态, 最后一帧图像)。状态: stable/empty/black。
        """
        rec = get_recognizer()
        prev: list[str] = []
        last_img = None
        for _ in range(3):
            img = capture_roi(rect, shop_roi)
            last_img = img
            if looks_black(img):
                return [], "black", img
            ops = rec.recognize_shop(img)
            if ops:
                if prev and set(ops) == set(prev):
                    return ops, "stable", img
                prev = ops
            time.sleep(0.3)
        return prev, ("stable" if prev else "empty"), last_img

    def detect_round(rect) -> int | None:
        """若已标定回合数区域，OCR 识别当前回合数（1-15）。"""
        corners = to_corners(current_roi_config().get("round_area"))
        if not corners:
            return None
        try:
            img = capture_roi(rect, corners)
            result, _ = get_recognizer().ocr(img, use_cls=False)
            for item in (result or []):
                if not item or len(item) < 2:
                    continue
                match = re.search(r"\d+", str(item[1]))
                if match:
                    value = int(match.group())
                    if 1 <= value <= 15:
                        return value
        except Exception:
            log.exception("回合数识别失败")
        return None

    def diagnose_window(cfg: dict) -> str:
        title = get_game_title(cfg)
        state = find_game_window_state(title)
        if not state.get("found"):
            titles = list_visible_windows(12)
            sample = " / ".join(titles[:5]) if titles else "无可见窗口"
            return f"未检测到'{title}'窗口（可见窗口示例: {sample}）"
        if state.get("minimized"):
            return "游戏窗口已最小化，请恢复后再试"
        if (state.get("elevated") is True
                and not current_process_is_elevated()):
            return "游戏以管理员权限运行，请右键本程序'以管理员身份运行'"
        return "游戏窗口暂时无法截图，请保持窗口非最小化"

    def on_real_trigger():
        if not ocr_lock.acquire(blocking=False):
            return
        try:
            cfg = current_roi_config()
            shop_roi = to_corners(cfg.get("shop_area"))
            if not shop_roi:
                run_prediction(last_shop_ops,
                               "未找到 ROI 配置，请运行 ROI标定工具")
                return
            refresh_roi = to_corners(cfg.get("refresh_button"))
            if template_state["ratio"] is not None:
                refresh_roi = template_state["ratio"]
            if refresh_roi:
                trigger.refresh_roi_ratio = refresh_roi

            rect = get_window_rect(get_game_title(cfg))
            if rect is None:
                run_prediction(last_shop_ops, diagnose_window(cfg))
                return
            if not model_ready.is_set():
                run_prediction(last_shop_ops, "识别模型加载中，请稍候…")
                return

            ops, state, img = recognize_stable(rect, shop_roi)
            if state == "black":
                run_prediction(last_shop_ops,
                               "截图全黑：游戏可能处于独占全屏，"
                               "请切换为窗口化/无边框窗口模式")
                return
            if ops:
                status = f"已识别 {len(ops)} 名: " + ", ".join(ops)
                run_prediction(ops, status)
                round_value = detect_round(rect)
                if round_value is not None:
                    window.round_signal.emit(round_value)
            else:
                maybe_save_snapshot(img)
                run_prediction(last_shop_ops,
                               "未识别到商店干员 (F2/点击/自动轮询触发)")
        except Exception as exc:
            log.exception("识别流程异常")
            run_prediction(last_shop_ops, f"识别出错: {exc}")
        finally:
            ocr_lock.release()

    def on_simulate():
        sample_count = min(5, len(all_ops))
        shop_ops = random.sample(all_ops, sample_count) if sample_count > 0 else []
        run_prediction(shop_ops, "模拟刷新: " + ", ".join(shop_ops), record=False)

    def on_params_changed(*_):
        nonlocal current_params
        current_params = window.get_params()
        poller.set_enabled(bool(current_params.get("auto", True)))
        run_prediction(last_shop_ops, window.status_label.text(), record=False)

    def on_reset_stats():
        nonlocal last_recorded
        stats.reset()
        last_recorded = None
        window.stats_signal.emit(stats.as_text())
        log.info("刷新统计已清零")

    def reload_rules(data: dict):
        """导入新配置后重建预测器与下拉选项。"""
        nonlocal rules, predictor, all_ops
        rules = data
        predictor = Predictor(data)
        all_ops = collect_operators(data)
        strategies, covenants = collect_choices(data)
        window.reload_items(strategies, covenants)
        run_prediction(last_shop_ops, window.status_label.text(), record=False)

    def on_import_rules():
        path, _ = QFileDialog.getOpenFileName(
            window, "导入攻略配置 (strategy_rules.json)", str(BASE_DIR),
            "JSON (*.json);;All Files (*)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            comps = data.get("comps")
            if (not isinstance(comps, list) or not comps
                    or not all(isinstance(c.get("name"), str) and c.get("name")
                               for c in comps)):
                raise ValueError("文件缺少有效的 comps 阵容列表")
            if RULES_PATH.exists():
                shutil.copy2(RULES_PATH,
                             RULES_PATH.with_name("strategy_rules.backup.json"))
            RULES_PATH.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8")
            reload_rules(data)
            window.status_signal.emit(
                f"已导入配置: {Path(path).name}（{len(comps)} 个阵容，"
                "原配置已备份）")
            log.info("导入配置成功: %s", path)
        except Exception as exc:
            window.status_signal.emit(f"导入失败: {exc}")
            log.exception("导入配置失败")

    window.simulate_requested.connect(on_simulate)
    window.params_changed.connect(on_params_changed)
    window.reset_stats_requested.connect(on_reset_stats)
    window.import_rules_requested.connect(on_import_rules)

    initial_roi = current_roi_config()
    refresh_roi_ratio = to_corners(initial_roi.get("refresh_button"))
    trigger = TriggerManager(
        get_rect_fn=lambda: get_window_rect(
            get_game_title(current_roi_config())),
        refresh_roi_ratio=refresh_roi_ratio,
        on_trigger_fn=on_real_trigger,
        delay=0.4,
        hotkey=hotkey,
    )
    trigger.start()

    poller = AutoPoller(
        get_rect_fn=lambda: get_window_rect(
            get_game_title(current_roi_config())),
        shop_roi_fn=lambda: to_corners(current_roi_config().get("shop_area")),
        on_change_fn=on_real_trigger,
        interval=poll_interval,
        idle_interval=3.0,
    )
    poller.start()

    def refine_refresh_template():
        """启动时用模板图精定位刷新按钮（同分辨率下比比例 ROI 更准）。"""
        tpl_path = BASE_DIR / "config" / "templates" / "refresh_btn.png"
        if not tpl_path.exists():
            return
        try:
            rect = get_window_rect(get_game_title(current_roi_config()))
            if rect is None:
                return
            ratio = locate_refresh_template(rect, tpl_path)
            if ratio:
                template_state["mtime"] = tpl_path.stat().st_mtime
                template_state["ratio"] = ratio
                trigger.refresh_roi_ratio = ratio
                log.info("模板精定位刷新按钮成功: %s", [round(v, 4) for v in ratio])
        except Exception:
            log.exception("模板定位失败")

    def startup_worker():
        refine_refresh_template()
        try:
            get_recognizer()
        except Exception:
            log.exception("识别模型加载失败")
            window.status_signal.emit("识别模型加载失败，详见 logs/app.log")
        time.sleep(1.0)
        try:
            state = find_game_window_state(GAME_TITLE_KEYWORD)
            if state.get("found"):
                if state.get("minimized"):
                    window.status_signal.emit(
                        "提示: 游戏窗口处于最小化，恢复窗口后自动识别")
                elif (state.get("elevated") is True
                        and not current_process_is_elevated()):
                    window.status_signal.emit(
                        "提示: 游戏以管理员权限运行，请以管理员身份运行本程序，"
                        "否则点击/F2 无法触发")
        except Exception:
            pass

    def on_quit():
        poller.stop()
        trigger.stop()
        log.info("退出")

    app.aboutToQuit.connect(on_quit)
    threading.Thread(target=startup_worker, daemon=True).start()

    window.stats_signal.emit(stats.as_text())
    init_status = ("已加载 ROI 配置 (点击刷新 / F2 / 自动轮询)"
                   if to_corners(initial_roi.get("shop_area"))
                   else "未找到 ROI 配置，请运行 ROI标定工具")
    run_prediction(last_shop_ops, init_status, record=False)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
