# -*- coding: utf-8 -*-
"""刷新统计：记录每次刷新见过的干员，帮助判断卡池走向。纯本地计数。"""
from __future__ import annotations

import json
from pathlib import Path


class SeenStats:
    def __init__(self, path):
        self.path = Path(path)
        self.counts: dict[str, int] = {}
        self._load()

    def _load(self) -> None:
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self.counts = {str(k): int(v) for k, v in data.items()
                                   if isinstance(v, int) and v > 0}
        except Exception:
            self.counts = {}

    def add(self, ops) -> None:
        changed = False
        for op in ops:
            if not op:
                continue
            self.counts[op] = self.counts.get(op, 0) + 1
            changed = True
        if changed:
            self._save()

    def reset(self) -> None:
        self.counts = {}
        self._save()

    def as_text(self, top_n: int = 10) -> str:
        if not self.counts:
            return "统计清零（自动记录每次刷新见过的干员）"
        items = sorted(self.counts.items(), key=lambda kv: -kv[1])[:top_n]
        return "本局见过: " + "  ".join(f"{name}×{n}" for name, n in items)

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self.counts, ensure_ascii=False, indent=1),
                encoding="utf-8")
        except Exception:
            pass
