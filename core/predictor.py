# -*- coding: utf-8 -*-
"""根据策略、被 Ban 盟约、回合数与商店干员计算阵容契合度、操作倾向与单卡推荐度。

打分系数默认与 v1.0 一致，可通过 strategy_rules.json 的 weights 字段覆盖，
改攻略不用改代码。
"""
from __future__ import annotations

DEFAULT_WEIGHTS = {
    "banned_base": 8,
    "base_score": 32,
    "strategy_match_bonus": 24,
    "strategy_miss_bonus": 8,
    "round_split": [4, 7],
    "round_weights": {          # [early_ops 权重, core 权重, support 权重]
        "early": [14, 16, 10],
        "mid": [5, 18, 11],
        "late": [2, 22, 12],
    },
    "tendency_base": {          # 按回合数的基础倾向 [升本, 刷牌, 存钱]
        "<=3": [35, 15, 50],
        "<=6": [40, 30, 30],
        "<=9": [25, 55, 20],
        "else": [10, 78, 12],
    },
    "tendency_step": {          # 策略名包含子串时的倾向偏移，先命中先生效
        "速升": [20, -10, -10],
        "赌": [-15, 25, -10],
        "低本": [-15, 25, -10],
        "稳健": [-5, -10, 15],
        "运营": [-5, -10, 15],
        "连胜": [10, 5, -15],
    },
    "card_base": {
        "default": 22,
        "core": 82, "support": 62, "early": 58, "early_late": 35,
        "fallback": 48,
        "second_core": 68, "second_support": 50, "second_early": 52,
        "banned": 12, "factor": 16,
    },
}


def _merge_weights(rules: dict) -> dict:
    base = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
            for k, v in DEFAULT_WEIGHTS.items()}
    for key, value in (rules.get("weights") or {}).items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            base[key].update(value)
        else:
            base[key] = value
    return base


class Predictor:
    """根据策略、被 Ban 盟约、回合数与商店干员计算推荐结果。"""

    def __init__(self, rules: dict):
        self.rules = rules
        self.comps = rules.get("comps", [])
        self.w = _merge_weights(rules)

    def predict(self, strategy: str, banned_covenants: list[str] | set[str],
                round_num: int, shop_ops: list[str]) -> dict:
        banned = {c for c in (banned_covenants or []) if c and c != "无"}
        shop_set = set(shop_ops or [])
        comp_scores = []

        for comp in self.comps:
            req_cov = comp.get("required_covenant", "")
            is_banned = bool(req_cov and req_cov in banned)
            core_ops = set(comp.get("core_ops", []))
            support_ops = set(comp.get("support_ops", []))
            early_ops = set(comp.get("early_ops", []))
            best_strats = comp.get("best_strategies", [])

            if is_banned:
                score = self.w["banned_base"]
            else:
                score = self.w["base_score"]
                score += (self.w["strategy_match_bonus"] if strategy in best_strats
                          else self.w["strategy_miss_bonus"])
                core_hits = len(shop_set & core_ops)
                sup_hits = len(shop_set & support_ops)
                early_hits = len(shop_set & early_ops)
                split = self.w["round_split"]
                tier = ("early" if round_num <= split[0]
                        else "mid" if round_num <= split[1] else "late")
                e_w, c_w, s_w = self.w["round_weights"][tier]
                score += early_hits * e_w + core_hits * c_w + sup_hits * s_w

            score = max(5, min(99, int(round(score))))
            comp_scores.append({
                "name": comp.get("name", "未知阵容"),
                "required_covenant": req_cov,
                "score": score,
                "banned": is_banned,
                "comp": comp,
            })

        comp_scores.sort(key=lambda x: x["score"], reverse=True)
        top_comps = [{"name": item["name"],
                      "required_covenant": item["required_covenant"],
                      "score": item["score"],
                      "banned": item["banned"]}
                     for item in comp_scores[:2]]

        actions = self._calc_action_tendency(strategy, round_num, shop_set, comp_scores)
        card_recs = self._calc_card_recs(round_num, shop_ops, comp_scores)
        return {"top_comps": top_comps, "actions": actions, "card_recs": card_recs}

    def _calc_action_tendency(self, strategy: str, round_num: int,
                              shop_set: set, comp_scores: list) -> dict:
        w = self.w
        tb = w["tendency_base"]
        if round_num <= 3:
            up, roll, save = tb["<=3"]
        elif round_num <= 6:
            up, roll, save = tb["<=6"]
        elif round_num <= 9:
            up, roll, save = tb["<=9"]
        else:
            up, roll, save = tb["else"]

        for keyword, (du, dr, ds) in w["tendency_step"].items():
            if keyword in strategy:
                up += du
                roll += dr
                save += ds
                break

        valid_tops = [c for c in comp_scores if not c["banned"]]
        if valid_tops:
            top_comp = valid_tops[0]["comp"]
            if shop_set & set(top_comp.get("core_ops", [])):
                roll += 10
                save -= 10

        up = max(5, up)
        roll = max(5, roll)
        save = max(5, save)
        total = up + roll + save
        up_pct = int(round(up * 100 / total))
        roll_pct = int(round(roll * 100 / total))
        save_pct = 100 - up_pct - roll_pct
        return {"升本": up_pct, "刷牌": roll_pct, "存钱": save_pct}

    def _calc_card_recs(self, round_num: int, shop_ops: list,
                        comp_scores: list) -> list:
        valid_tops = [c for c in comp_scores if not c["banned"]]
        primary = valid_tops[0] if len(valid_tops) >= 1 else None
        secondary = valid_tops[1] if len(valid_tops) >= 2 else None
        banned_comps = [c for c in comp_scores if c["banned"]]
        cb = self.w["card_base"]

        recs = []
        for op in shop_ops or []:
            score = cb["default"]
            reason = "不契合"

            if primary:
                p_comp = primary["comp"]
                p_factor = primary["score"] / 100.0
                if op in p_comp.get("core_ops", []):
                    score = int(round(cb["core"] + cb["factor"] * p_factor))
                    reason = "核心必抓"
                elif op in p_comp.get("support_ops", []):
                    score = int(round(cb["support"] + cb["factor"] * p_factor))
                    reason = "体系拼图"
                elif op in p_comp.get("early_ops", []):
                    if round_num <= 4:
                        score = int(round(cb["early"] + cb["factor"] * p_factor))
                        reason = "前期打工"
                    else:
                        score = cb["early_late"]
                        reason = "后期乏力"
                elif op in p_comp.get("fallback_ops", []):
                    score = int(round(cb["fallback"] + cb["factor"] * p_factor))
                    reason = "平民替代"

            if reason == "不契合" and secondary:
                s_comp = secondary["comp"]
                if op in s_comp.get("core_ops", []):
                    score = cb["second_core"]
                    reason = "备选核心"
                elif op in s_comp.get("support_ops", []):
                    score = cb["second_support"]
                    reason = "备选拼图"
                elif op in s_comp.get("early_ops", []) and round_num <= 4:
                    score = cb["second_early"]
                    reason = "前期打工"
                elif op in s_comp.get("fallback_ops", []):
                    score = int(cb["fallback"] * 0.85)  # 备选的替代分略低
                    reason = "平民替代"

            if reason == "不契合":
                # 平民替代：扫描所有未 Ban 阵容的 fallback_ops，
                # 即使没有核心/辅助匹配也能给低星干员合理推荐
                for v_item in valid_tops:
                    fb = v_item["comp"].get("fallback_ops", [])
                    if op in fb:
                        score = cb["fallback"]
                        reason = "平民替代"
                        break

            if reason == "不契合":
                for b_item in banned_comps:
                    bc = b_item["comp"]
                    if op in bc.get("core_ops", []) or op in bc.get("support_ops", []):
                        score = cb["banned"]
                        reason = "盟约被Ban"
                        break

            score = max(5, min(99, score))
            recs.append({"name": op, "score": score, "reason": reason})

        recs.sort(key=lambda x: x["score"], reverse=True)
        return recs
