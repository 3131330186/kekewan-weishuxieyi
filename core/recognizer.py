# -*- coding: utf-8 -*-
"""识别商店截图中的干员名称：OCR + 置信度过滤 + 位置带过滤 + 模糊/编辑距离纠错。"""
from __future__ import annotations

from difflib import get_close_matches

from rapidocr_onnxruntime import RapidOCR

_NOISE_CHARS = " \u3000·.,，。:：;；|｜()（）[]【】'"


class Recognizer:
    """识别商店截图中的干员名称。"""

    def __init__(self, operator_names: list[str],
                 min_score: float = 0.55, match_cutoff: float = 0.6,
                 band_tolerance: float = 0.18):
        self.operator_names = list(operator_names)
        self.min_score = min_score
        self.match_cutoff = match_cutoff
        # 干员名集中在同一条水平带内；带内 y 中心最大跨度（占 ROI 高度比例）
        self.band_tolerance = band_tolerance
        self.ocr = RapidOCR()

    def recognize_shop(self, img) -> list[str]:
        """接收 OpenCV BGR 图像，按首次匹配顺序返回干员名称。"""
        if img is None or getattr(img, "size", 1) == 0 or not self.operator_names:
            return []
        # 商店文字全部水平正立，关闭方向分类模型（约省 1/3 识别耗时）
        result, _ = self.ocr(img, use_cls=False)
        img_h = max(1, img.shape[0])
        matched: list[tuple[float, str]] = []  # (y中心占比, 干员名) 不去重
        for item in (result or []):
            if not item or len(item) < 2:
                continue
            text = str(item[1])
            if len(item) >= 3:
                try:
                    if float(item[2]) < self.min_score:
                        continue  # 丢弃低置信度噪声，避免误匹配
                except (TypeError, ValueError):
                    pass
            text = self._clean(text)
            if not text:
                continue
            name = self._match(text)
            if not name:
                continue
            y_center = 0.0
            if len(item) >= 3 and getattr(item[0], "__len__", None):
                try:
                    y_center = sum(float(p[1]) for p in item[0]) / len(item[0]) / img_h
                except (TypeError, ValueError, IndexError):
                    y_center = 0.0
            matched.append((y_center, name))

        matched = self._band_filter(matched)
        names: dict[str, None] = {}  # dict 保持首次出现顺序
        for _, name in matched:
            if name not in names:
                names[name] = None
        return list(names)

    def recognize(self, image_bgr) -> list[str]:
        return self.recognize_shop(image_bgr)

    def _band_filter(self, rows: list[tuple[float, str]]) -> list[tuple[float, str]]:
        """只保留占多数的水平带：画面其他位置的孤立误匹配被丢弃。

        仅当存在严格多数带（≥2 条且超过一半）时才过滤，否则全部保留。
        """
        if len(rows) < 3:
            return rows
        tol = self.band_tolerance
        best: list[float] = []
        for y, _ in rows:
            band = [other for other, _ in rows if abs(other - y) <= tol]
            if len(band) > len(best):
                best = band
        if len(best) >= 2 and len(best) * 2 > len(rows):
            return [row for row in rows if row[0] in best]
        return rows

    @staticmethod
    def _clean(text: str) -> str:
        for ch in _NOISE_CHARS:
            text = text.replace(ch, "")
        return text.strip()

    def _match(self, text: str):
        if text in self.operator_names:
            return text
        matches = get_close_matches(text, self.operator_names, n=1,
                                    cutoff=self.match_cutoff)
        if matches:
            return matches[0]
        # 编辑距离 ≤1 纠错：处理 OCR 漏字/多字（如"歌蕾蒂娅"→"歌蕾蒂"）
        best, best_dist = None, 2
        for name in self.operator_names:
            if abs(len(name) - len(text)) > 1:
                continue
            dist = _edit_distance(text, name)
            if dist < best_dist:
                best, best_dist = name, dist
        return best if best_dist <= 1 else None


def _edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1,
                               previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]
