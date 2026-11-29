# -*- coding: utf-8 -*-
"""窗口定位与截图：DPI 感知、hwnd 缓存、mss 实例复用、运行诊断。"""
from __future__ import annotations

import ctypes
import threading
from pathlib import Path
from typing import Optional

import mss
import numpy as np
import win32gui

GAME_TITLE_KEYWORD = "明日方舟"

_local = threading.local()
_cache_lock = threading.Lock()
_cached_hwnd: Optional[int] = None


def _get_sct():
    """mss 实例与创建它的线程绑定（GDI 句柄不能跨线程），线程局部复用。"""
    sct = getattr(_local, "sct", None)
    if sct is None:
        sct = mss.mss()
        _local.sct = sct
    return sct


def _client_rect(hwnd) -> Optional[tuple]:
    try:
        _, _, width, height = win32gui.GetClientRect(hwnd)
        if width <= 0 or height <= 0:
            return None
        left, top = win32gui.ClientToScreen(hwnd, (0, 0))
        return (left, top, width, height)
    except win32gui.error:
        return None


def _set_thread_dpi_aware():
    """将当前线程切换为 per-monitor DPI 感知，返回用于恢复的上下文。"""
    set_dpi = ctypes.windll.user32.SetThreadDpiAwarenessContext
    set_dpi.argtypes = [ctypes.c_void_p]
    set_dpi.restype = ctypes.c_void_p
    return set_dpi, set_dpi(ctypes.c_void_p(-3))


def get_window_rect(title_keyword: str = GAME_TITLE_KEYWORD, use_cache: bool = True):
    """返回首个匹配且可截图窗口的客户区屏幕坐标 (left, top, width, height)。

    带 hwnd 缓存：命中缓存时只做单窗口校验，避免每次点击都全量枚举窗口。
    """
    global _cached_hwnd
    if use_cache:
        with _cache_lock:
            hwnd = _cached_hwnd
        if hwnd is not None:
            try:
                if (win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd)
                        and not win32gui.IsIconic(hwnd)
                        and title_keyword in win32gui.GetWindowText(hwnd)):
                    rect = _client_rect(hwnd)
                    if rect is not None:
                        return rect
            except win32gui.error:
                pass
            with _cache_lock:
                _cached_hwnd = None

    rect: Optional[tuple] = None
    set_dpi, previous = _set_thread_dpi_aware()
    try:
        def find_window(hwnd, _):
            nonlocal rect
            if rect is not None:
                return True
            if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
                return True
            if title_keyword not in win32gui.GetWindowText(hwnd):
                return True
            candidate = _client_rect(hwnd)
            if candidate is not None:
                rect = candidate
                with _cache_lock:
                    _cached_hwnd = hwnd
                return False  # 停止枚举
            return True

        try:
            win32gui.EnumWindows(find_window, None)
        except win32gui.error:
            pass
    finally:
        if previous:
            set_dpi(previous)
    return rect


def find_game_window_state(title_keyword: str = GAME_TITLE_KEYWORD) -> dict:
    """诊断：游戏窗口是否存在（含最小化）、提权状态。不修改缓存。"""
    state = {"found": False, "minimized": False, "visible": False,
             "elevated": None, "pid": None}
    found_hwnd = None
    set_dpi, previous = _set_thread_dpi_aware()
    try:
        def cb(hwnd, _):
            nonlocal found_hwnd
            if found_hwnd is None and title_keyword in win32gui.GetWindowText(hwnd):
                found_hwnd = hwnd
                return False
            return True

        try:
            win32gui.EnumWindows(cb, None)
        except win32gui.error:
            pass
    finally:
        if previous:
            set_dpi(previous)

    if found_hwnd is None:
        return state
    state["found"] = True
    state["visible"] = bool(win32gui.IsWindowVisible(found_hwnd))
    state["minimized"] = bool(win32gui.IsIconic(found_hwnd))
    try:
        _, pid = win32gui.GetWindowThreadProcessId(found_hwnd)
        state["pid"] = pid
        state["elevated"] = _process_elevated_for_us(pid)
    except Exception:
        pass
    return state


def _process_elevated_for_us(pid) -> Optional[bool]:
    """True: 目标进程权限高于我们（可能以管理员运行）；False: 可访问；None: 未知。"""
    try:
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return False
        return ctypes.windll.kernel32.GetLastError() == 5  # ERROR_ACCESS_DENIED
    except Exception:
        return None


def current_process_is_elevated() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def list_visible_windows(max_count: int = 20) -> list:
    """列出当前可见窗口标题（诊断用）。"""
    out: list = []

    def cb(hwnd, _):
        if len(out) >= max_count:
            return False
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd).strip()
            if title:
                out.append(title)
        return True

    try:
        win32gui.EnumWindows(cb, None)
    except win32gui.error:
        pass
    return out


def looks_black(img) -> bool:
    """截图是否接近纯黑（独占全屏模式下 GDI 抓屏的典型表现）。"""
    if img is None or getattr(img, "size", 1) == 0:
        return False
    try:
        h, w = img.shape[:2]
        small = img[::max(1, h // 32), ::max(1, w // 32)].astype(np.float32)
        lum = small.mean(axis=2)
        return bool(float(lum.mean()) < 8.0 and float(lum.std()) < 6.0)
    except Exception:
        return False


def capture_roi(rect, roi_ratio) -> np.ndarray:
    """按 [x1, y1, x2, y2] 相对角点截图，返回 BGR 图像。"""
    win_left, win_top, win_w, win_h = rect
    x1, y1, x2, y2 = roi_ratio
    if (win_w <= 0 or win_h <= 0 or not (0 <= x1 <= x2 <= 1)
            or not (0 <= y1 <= y2 <= 1)):
        raise ValueError("客户区尺寸必须为正，ROI 角点比例必须在 0 到 1 之间且有序")
    left = min(round(win_w * x1), win_w - 1)
    top = min(round(win_h * y1), win_h - 1)
    monitor = {
        "left": win_left + left,
        "top": win_top + top,
        "width": max(1, round(win_w * x2) - left),
        "height": max(1, round(win_h * y2) - top),
    }
    sct = _get_sct()
    try:
        raw = sct.grab(monitor)
    except Exception:
        # 显示器配置变化等导致的实例失效：重建一次再试
        _local.sct = None
        sct = _get_sct()
        raw = sct.grab(monitor)
    return np.asarray(raw)[:, :, :3].copy()


def locate_refresh_template(rect, template_path, threshold: float = 0.75):
    """用刷新按钮模板图在窗口内精定位，返回相对角点 [x1,y1,x2,y2]；失败返回 None。

    模板按物理像素保存，跨分辨率会失效——失败时调用方应回退到比例 ROI。
    """
    try:
        import cv2
    except ImportError:
        return None
    tpl = cv2.imread(str(template_path), cv2.IMREAD_COLOR)
    if tpl is None:
        return None
    try:
        img = capture_roi(rect, (0.0, 0.0, 1.0, 1.0))
    except Exception:
        return None
    if img is None or img.size == 0:
        return None
    th, tw = tpl.shape[:2]
    if th >= img.shape[0] or tw >= img.shape[1]:
        return None
    result = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(result)
    if max_val < threshold:
        return None
    x, y = max_loc
    h, w = img.shape[:2]
    return [x / w, y / h, (x + tw) / w, (y + th) / h]
