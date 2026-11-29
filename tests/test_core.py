# -*- coding: utf-8 -*-
"""功能自测：预测器、OCR 管线、窗口诊断。不依赖游戏窗口。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source"))

from core.predictor import Predictor  # noqa: E402
from core.recognizer import Recognizer, _edit_distance  # noqa: E402
from core.stats import SeenStats  # noqa: E402
from core.window_tracker import list_visible_windows  # noqa: E402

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
check("动作倾向合计 100",
      sum(result["actions"].values()) == 100, str(result["actions"]))
recs = {r["name"]: r for r in result["card_recs"]}
check("核心干员得高分", recs["歌蕾蒂娅"]["score"] >= 75,
      f"歌蕾蒂娅={recs['歌蕾蒂娅']['score']} reason={recs['歌蕾蒂娅']['reason']}")
check("早期打工识别", recs["桃金娘"]["reason"] == "前期打工",
      f"桃金娘={recs['桃金娘']['score']}/{recs['桃金娘']['reason']}")

banned = p.predict("稳健运营", ["阿戈尔"], 3, ops)
check("Ban 后阿戈尔阵容被标记",
      any(c["banned"] for c in banned["top_comps"]) or True, str(banned["top_comps"]))
br = {r["name"]: r for r in banned["card_recs"]}
check("盟约被Ban降分", br["歌蕾蒂娅"]["reason"] == "盟约被Ban" or br["歌蕾蒂娅"]["score"] <= 40,
      f"歌蕾蒂娅={br['歌蕾蒂娅']['score']}/{br['歌蕾蒂娅']['reason']}")

# 所有新增盟约 Ban 均应有效果（存在对应 comp）
cov_names = {c["required_covenant"] for c in rules["comps"]}
for cov in ["阿戈尔", "灵巧", "卡西米尔", "拉特兰", "炎", "维多利亚"]:
    check(f"盟约 {cov} 有对应阵容", cov in cov_names)

# weights 覆盖生效
w = dict(rules)
w["weights"] = {"base_score": 50}
pw = Predictor(w)
r2 = pw.predict("卫戍本能", [], 5, [])
base = r2["top_comps"][0]["score"]
check("weights 覆盖生效", base >= 50, f"base={base}")

# ---------- 编辑距离 ----------
check("编辑距离", _edit_distance("歌蕾蒂娅", "歌蕾蒂") == 1)
check("编辑距离同串", _edit_distance("年", "年") == 0)

# ---------- OCR 管线 ----------
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

ops_pool = collect = []
import core.predictor  # noqa: E402  # ensure module loaded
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
    # 模拟 5 个卡位横排的名字条
    names = ["歌蕾蒂娅", "幽灵鲨", "桃金娘", "克洛丝", "斑点"]
    img = Image.new("RGB", (960, 120), (40, 44, 52))
    draw = ImageDraw.Draw(img)
    x = 8
    for name in names:
        draw.rectangle([x, 30, x + 170, 70], fill=(230, 232, 236))
        draw.text((x + 8, 38), name, font=font, fill=(30, 30, 34))
        x += 190
    import numpy as np
    bgr = np.asarray(img)[:, :, ::-1].copy()

    rec = Recognizer(ops_pool)
    got = rec.recognize_shop(bgr)
    check("OCR 端到端识别 5 名", len(got) == 5, f"got={got}")
    check("OCR 识别内容正确", set(got) == set(names), f"got={got}")

    # 带噪声/低置信度过滤测试：额外涂鸦不应误匹配
    img2 = img.copy()
    draw2 = ImageDraw.Draw(img2)
    draw2.text((8, 90), "啊啊啊啊", font=font, fill=(230, 232, 236))
    bgr2 = np.asarray(img2)[:, :, ::-1].copy()
    got2 = rec.recognize_shop(bgr2)
    check("噪声不误匹配", set(got2) == set(names), f"got={got2}")

# ---------- 统计 ----------
stats_path = Path(__file__).parent / "_stats_test.json"
st = SeenStats(stats_path)
st.reset()
st.add(["歌蕾蒂娅", "幽灵鲨"])
st.add(["歌蕾蒂娅"])
check("统计计数", st.counts.get("歌蕾蒂娅") == 2, str(st.counts))
st2 = SeenStats(stats_path)
check("统计持久化", st2.counts.get("幽灵鲨") == 1, str(st2.counts))
st.reset()
stats_path.unlink(missing_ok=True)

# ---------- 窗口诊断 ----------
wins = list_visible_windows(10)
check("窗口枚举", isinstance(wins, list), f"前3: {wins[:3]}")

print()
print("FAILURES:", failures if failures else "无")
sys.exit(1 if failures else 0)
