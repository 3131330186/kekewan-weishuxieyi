# -*- coding: utf-8 -*-
"""功能自测：预测器、OCR 管线（含文本带过滤）、统计、黑屏检测。不依赖游戏窗口。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source"))

import numpy as np  # noqa: E402

from core.predictor import Predictor  # noqa: E402
from core.recognizer import Recognizer, _edit_distance  # noqa: E402
from core.stats import SeenStats  # noqa: E402
from core.window_tracker import list_visible_windows, looks_black  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "source"
rules = json.loads((ROOT / "config" / "strategy_rules.json").read_text(encoding="utf-8"))

failures = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name} {detail}")
    if not cond:
        failures.append(name)


# ---------- Predictor ----------
p = Predictor(rules)
ops = ["歌蕾蒂娅", "幽灵鲨", "桃金娘", "克洛丝", "斑点"]
result = p.predict("稳健运营", [], 3, ops)
check("predict 返回结构", set(result) == {"top_comps", "actions", "card_recs"}, str(list(result)))
check("top2 阵容", len(result["top_comps"]) == 2)
check("动作倾向合计 100", sum(result["actions"].values()) == 100, str(result["actions"]))
recs = {r["name"]: r for r in result["card_recs"]}
check("核心干员得高分", recs["歌蕾蒂娅"]["score"] >= 75,
      f"歌蕾蒂娅={recs['歌蕾蒂娅']['score']}/{recs['歌蕾蒂娅']['reason']}")
check("早期打工识别", recs["桃金娘"]["reason"] == "前期打工",
      f"桃金娘={recs['桃金娘']['score']}/{recs['桃金娘']['reason']}")

# fallback_ops 平民替代（用只在 fallback_ops 不在 early_ops 的干员）
fallback_result = p.predict("稳健运营", [], 3, ["梓兰", "慕斯", "角峰", "远山"])
fr = {r["name"]: r for r in fallback_result["card_recs"]}
check("平民替代评分", fr.get("梓兰", {}).get("reason") == "平民替代",
      f"梓兰={fr.get('梓兰', {}).get('score')}/{fr.get('梓兰', {}).get('reason')}")
check("平民替代分值区间", 35 <= fr.get("慕斯", {}).get("score", 0) <= 65,
      f"慕斯={fr.get('慕斯', {}).get('score')}/{fr.get('慕斯', {}).get('reason')}")

# 平民速成阵容无盟约限制
budget = [c for c in rules["comps"] if c["name"] == "平民速成·稳扎稳打"]
check("平民阵容存在", len(budget) == 1)
check("平民阵容无盟约限制", budget[0]["required_covenant"] == "")
check("平民阵容有 fallback", len(budget[0].get("fallback_ops", [])) >= 5)

# 每个阵容都有 fallback_ops
all_have_fallback = all(c.get("fallback_ops") for c in rules["comps"])
check("所有阵容有 fallback_ops", all_have_fallback)

banned = p.predict("稳健运营", ["阿戈尔"], 3, ops)
br = {r["name"]: r for r in banned["card_recs"]}
check("盟约被Ban降分", br["歌蕾蒂娅"]["reason"] == "盟约被Ban" or br["歌蕾蒂娅"]["score"] <= 40,
      f"歌蕾蒂娅={br['歌蕾蒂娅']['score']}/{br['歌蕾蒂娅']['reason']}")

cov_names = {c["required_covenant"] for c in rules["comps"]}
for cov in ["阿戈尔", "灵巧", "卡西米尔", "拉特兰", "炎", "维多利亚"]:
    check(f"盟约 {cov} 有对应阵容", cov in cov_names)

w = dict(rules)
w["weights"] = {"base_score": 50}
pw = Predictor(w)
check("weights 覆盖生效", pw.predict("卫戍本能", [], 5, [])["top_comps"][0]["score"] >= 50)

# ---------- 编辑距离 ----------
check("编辑距离", _edit_distance("歌蕾蒂娅", "歌蕾蒂") == 1)
check("编辑距离同串", _edit_distance("年", "年") == 0)

# ---------- 文本带过滤 ----------
rec = Recognizer(ops)
rows_ok = [(0.30, "歌蕾蒂娅"), (0.32, "幽灵鲨"), (0.31, "桃金娘"), (0.29, "克洛丝"), (0.33, "斑点")]
rows_noise = rows_ok + [(0.85, "夜莺")]  # 画面底部的孤立误匹配
kept = [n for _, n in rec._band_filter(rows_noise)]
check("文本带过滤剔除孤立噪声", kept == ["歌蕾蒂娅", "幽灵鲨", "桃金娘", "克洛丝", "斑点"], str(kept))
check("单带全保留不过滤", len(rec._band_filter(rows_ok)) == 5)
check("分散结果不误滤", len(rec._band_filter([(0.1, "歌蕾蒂娅"), (0.5, "幽灵鲨"), (0.9, "桃金娘")])) == 3)
check("少量行不过滤", len(rec._band_filter([(0.1, "歌蕾蒂娅"), (0.85, "斑点")])) == 2)

# ---------- OCR 管线（端到端） ----------
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

ops_pool = ["歌蕾蒂娅", "幽灵鲨", "归溟幽灵鲨", "乌尔比安", "斯卡蒂", "流明",
            "安哲拉", "深海色", "絮雨", "蓝毒", "浊心斯卡蒂", "极境",
            "能天使", "维什戴尔", "提丰", "伊内丝", "玛恩纳", "夜莺",
            "华法琳", "红蒂", "白面鸮", "巫恋", "风笛", "克洛丝",
            "寒芒克洛丝", "桃金娘", "砾", "德克萨斯", "梅", "芬", "斑点"]

font = None
for cand in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
             "C:/Windows/Fonts/simsun.ttc"):
    if Path(cand).exists():
        font = ImageFont.truetype(cand, 22)
        break
if font is None:
    print("[SKIP] 未找到中文字体，跳过 OCR 测试")
else:
    names = ["歌蕾蒂娅", "幽灵鲨", "桃金娘", "克洛丝", "斑点"]
    img = Image.new("RGB", (960, 120), (40, 44, 52))
    draw = ImageDraw.Draw(img)
    x = 8
    for name in names:
        draw.rectangle([x, 30, x + 170, 70], fill=(230, 232, 236))
        draw.text((x + 8, 38), name, font=font, fill=(30, 30, 34))
        x += 190
    bgr = np.asarray(img)[:, :, ::-1].copy()

    got = rec.recognize_shop(bgr)
    check("OCR 端到端识别 5 名", set(got) == set(names), f"got={got}")

    # 同名带 + 画面角落孤立的有效名 → 带过滤应剔除角落噪声
    img2 = img.copy()
    draw2 = ImageDraw.Draw(img2)
    draw2.text((8, 2), "斑点", font=font, fill=(230, 232, 236))  # 顶部孤立"斑点"
    bgr2 = np.asarray(img2)[:, :, ::-1].copy()
    got2 = rec.recognize_shop(bgr2)
    check("带过滤剔除顶部孤立名", set(got2) == set(names), f"got={got2}")

    # 纯噪声不误匹配
    img3 = img.copy()
    draw3 = ImageDraw.Draw(img3)
    draw3.text((8, 90), "啊啊啊啊", font=font, fill=(230, 232, 236))
    bgr3 = np.asarray(img3)[:, :, ::-1].copy()
    check("噪声不误匹配", set(rec.recognize_shop(bgr3)) == set(names))

# ---------- 黑屏检测 ----------
black = np.zeros((64, 64, 3), dtype=np.uint8)
check("纯黑判定", looks_black(black) is True)
noisy = np.random.default_rng(1).integers(0, 255, (64, 64, 3), dtype=np.uint8)
check("正常画面不误判", looks_black(noisy) is False)
dark_text = np.full((64, 64, 3), 20, dtype=np.uint8)  # 深色但有内容
check("深色非黑不误判", looks_black(dark_text) is False)

# ---------- 统计（轮数 + 见过率） ----------
stats_path = Path(__file__).parent / "_stats_test.json"
st = SeenStats(stats_path)
st.reset()
st.record_refresh(["歌蕾蒂娅", "幽灵鲨"])
st.record_refresh(["歌蕾蒂娅", "桃金娘"])
check("轮数累计", st.total == 2, str(st.total))
check("见过计数", st.counts.get("歌蕾蒂娅") == 2, str(st.counts))
text = st.as_text()
check("见过率输出", "50%" in text and "100%" in text, text)
st2 = SeenStats(stats_path)
check("统计持久化", st2.total == 2 and st2.counts.get("桃金娘") == 1)
st2.reset()
check("清零", st2.total == 0 and st2.counts == {})
# v1.1 旧格式迁移
stats_path.write_text(json.dumps({"歌蕾蒂娅": 3}, ensure_ascii=False), encoding="utf-8")
st3 = SeenStats(stats_path)
check("旧格式迁移", st3.counts.get("歌蕾蒂娅") == 3 and st3.total == 0, str(st3.counts))
stats_path.unlink(missing_ok=True)

# ---------- 窗口诊断 ----------
wins = list_visible_windows(10)
check("窗口枚举", isinstance(wins, list), f"前3: {wins[:3]}")

print()
print("FAILURES:", failures if failures else "无")
sys.exit(1 if failures else 0)
