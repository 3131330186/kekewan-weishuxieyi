# -*- coding: utf-8 -*-
"""刷新统计：记录刷新轮数与每轮见过的干员，输出见过率。纯本地计数。"""
from __future__ import annotations

import json
from pathlib import Path


class SeenStats:
    def __init__(self, path):
        self.path = Path(path)
        self.counts: dict[str, int] = {}
        self.total = 0  # 已刷新轮数
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return
            if "counts" in data:  # v1.2 新格式
                self.total = int(data.get("total_refreshes") or 0)
                raw = data.get("counts") or {}
            else:  # v1.1 旧格式迁移
                raw = data
            self.counts = {str(k): int(v) for k, v in raw.items()
                           if isinstance(v, int) and v > 0}
        except Exception:
            self.counts = {}
            self.total = 0

    def record_refresh(self, ops) -> None:
        """记录一次新商店内容：轮数 +1 并累计各干员出现次数。"""
        self.total += 1
        for op in ops:
            if not op:
                continue
            self.counts[op] = self.counts.get(op, 0) + 1
        self._save()

    def reset(self) -> None:
        self.counts = {}
        self.total = 0
        self._save()

    def as_text(self, top_n: int = 8) -> str:
        head = f"第{self.total}轮刷新"
        if not self.counts:
            return head + " | 统计中（自动记录每次刷新见过的干员）"
        items = sorted(self.counts.items(), key=lambda kv: -kv[1])[:top_n]
        parts = []
        for name, n in items:
            rate = f" {n / self.total * 100:.0f}%" if self.total else ""
            parts.append(f"{name}×{n}{rate}")
        return head + " | " + "  ".join(parts)

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps({"total_refreshes": self.total,
                            "counts": self.counts},
                           ensure_ascii=False, indent=1),
                encoding="utf-8")
        except Exception:
            pass
