# -*- coding: utf-8 -*-
"""全局触发器：点击刷新按钮延迟触发、F2 立即触发、后台轮询自动识别。"""
from __future__ import annotations

import threading
import time

import numpy as np
from pynput import keyboard, mouse

from core.window_tracker import capture_roi


class TriggerManager:
    """全局鼠标/键盘触发器：点击刷新按钮 ROI 延迟触发，F2 立即触发。"""

    def __init__(self, get_rect_fn, refresh_roi_ratio=None,
                 on_trigger_fn=None, delay=0.4, hotkey="f2"):
        self.get_rect_fn = get_rect_fn
        self.refresh_roi_ratio = refresh_roi_ratio
        self.on_trigger_fn = on_trigger_fn
        self.delay = delay
        hotkey = hotkey.lower()
        if len(hotkey) == 1:
            self.hotkey = keyboard.KeyCode.from_char(hotkey)
        else:
            self.hotkey = keyboard.Key[hotkey]
        self._lock = threading.Lock()
        self._timer = None
        self._mouse_listener = None
        self._key_listener = None

    def _on_click(self, x, y, button, pressed):
        listener = self._mouse_listener
        roi = self.refresh_roi_ratio
        if listener is None or roi is None:
            return
        if button != mouse.Button.left or not pressed:
            return
        rect = self.get_rect_fn()
        if rect is None:
            return
        left, top, w, h = rect
        x1, y1, x2, y2 = roi
        if not (left + w * x1 <= x <= left + w * x2):
            return
        if not (top + h * y1 <= y <= top + h * y2):
            return
        with self._lock:
            if self._mouse_listener is not listener:
                return
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.delay, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def _fire(self):
        with self._lock:
            if self._timer is not threading.current_thread():
                return
            self._timer = None
        self.on_trigger_fn()

    def _on_press(self, key):
        if key == self.hotkey and self._key_listener is not None:
            threading.Thread(target=self.on_trigger_fn, daemon=True).start()

    def start(self):
        with self._lock:
            if self._mouse_listener is not None:
                return
            self._mouse_listener = mouse.Listener(on_click=self._on_click)
            self._key_listener = keyboard.Listener(on_press=self._on_press)
            for listener in (self._mouse_listener, self._key_listener):
                listener.start()
                listener.wait()

    def stop(self):
        with self._lock:
            if self._mouse_listener is None:
                return
            self._mouse_listener.stop()
            self._key_listener.stop()
            self._mouse_listener = None
            self._key_listener = None
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None


class AutoPoller:
    """后台轮询商店区域，画面内容变化时自动触发识别（无需点击）。"""

    def __init__(self, get_rect_fn, shop_roi_fn, on_change_fn,
                 interval=1.2, idle_interval=3.0):
        self.get_rect_fn = get_rect_fn
        self.shop_roi_fn = shop_roi_fn
        self.on_change_fn = on_change_fn
        self.interval = interval
        self.idle_interval = idle_interval
        self._enabled = threading.Event()
        self._enabled.set()
        self._stop_evt = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._last_digest = None

    def set_enabled(self, flag: bool) -> None:
        if flag:
            self._enabled.set()
        else:
            self._enabled.clear()

    def reset_baseline(self) -> None:
        with self._lock:
            self._last_digest = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="auto-poller")
        self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()

    def _run(self) -> None:
        while not self._stop_evt.wait(0.5):
            if not self._enabled.is_set():
                continue
            roi = self.shop_roi_fn()
            if not roi:
                if self._stop_evt.wait(self.idle_interval):
                    break
                continue
            rect = self.get_rect_fn()
            if rect is None:
                # 窗口消失后重置基线：恢复窗口时自动重新识别
                with self._lock:
                    self._last_digest = None
                if self._stop_evt.wait(self.idle_interval):
                    break
                continue
            try:
                img = capture_roi(rect, roi)
                digest = _image_digest(img)
            except Exception:
                with self._lock:
                    self._last_digest = None
                continue
            with self._lock:
                changed = (self._last_digest is None
                           or _digest_diff(self._last_digest, digest) > 0.05)
                self._last_digest = digest
            if changed:
                try:
                    self.on_change_fn()
                except Exception:
                    pass


def _image_digest(img) -> np.ndarray:
    """粗粒度灰度指纹：抽样降采样 + 亮度量化，量化噪声不触发误报。"""
    h, w = img.shape[:2]
    small = img[::max(1, h // 24), ::max(1, w // 64)].astype(np.float32)
    gray = small.mean(axis=2)
    return (gray // 8).astype(np.uint8)


def _digest_diff(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        return 1.0
    return float((np.abs(a.astype(np.int16) - b.astype(np.int16)) > 2).mean())
