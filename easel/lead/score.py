"""Five-dimension lead scoring with positive and negative ('why not higher') reasons."""
from __future__ import annotations

import hashlib
import re
from typing import Any

from .models import BusinessProfile, LeadTier, ScoreDimensions, ScoredLead, utc_now_iso
from .reply import generate_all_drafts

_HIGH_INTENT_KEYWORDS = (
    "多少钱", "怎么收费", "报价", "怎么联系", "私信", "求推荐", "哪家好", "怎么买",
    "在哪里", "联系方式", "合作", "咨询", "想做", "准备找", "急需", "求购", "微信", "怎么预约",
)
_WEAK_INTENT_KEYWORDS = ("广告吧", "骗人的", "纯吐槽", "不用了", "已解决", "太贵了不买", "路过")
_URGENCY_HIGH = ("急", "今天", "这周", "本周", "马上", "尽快", "月底", "近期", "最近", "现在", "立刻")
_URGENCY_LOW = ("以后再说", "明年", "随便看看", "先收藏", "再想想")
_BUDGET_POSITIVE = ("预算", "报价", "价格", "千", "万", "元", "付费", "收费", "套餐", "方案")
_BUDGET_NEGATIVE = ("免费", "白嫖", "不要钱", "几十块", "越便宜越好", "9.9")

_COMMON_CITIES = (
    "北京", "上海", "广州", "深圳", "武汉", "杭州", "成都", "南京", "重庆",
    "西安", "苏州", "天津", "长沙", "郑州", "青岛", "厦门", "宁波", "合肥",
)


def _clamp(value: int, low: int = 0, high: int = 20) -> int:
    return max(low, min(high, int(value)))


def _split_tokens(text: str) -> list[str]:
    return [tok.strip() for tok in re.split(r"[,，、/\s;|]+", text or "") if tok.strip()]


def _make_lead_id(raw: dict[str, Any]) -> str:
    explicit = str(raw.get("lead_id") or "").strip()
    if explicit:
        return explicit
    platform = str(raw.get("platform") or "unknown").strip()
    post_id = str(raw.get("post_id") or "").strip()
    author = str(raw.get("author") or raw.get("author_id") or "").strip()
    comment = str(raw.get("comment") or "").strip()
    digest = hashlib.sha1(f"{platform}|{post_id}|{author}|{comment}".encode("utf-8")).hexdigest()[:12]
    return f"{platform}-{digest}"


def _tier_for_score(total: int) -> LeadTier:
    if total >= 80:
        return "S"
    if total >= 65:
        return "A"
    if total >= 45:
        return "B"
    return "C"


def score_lead(raw: dict[str, Any], profile: BusinessProfile, run_id: str = "") -> ScoredLead:
    """Score a single raw lead item across 5 dimensions and explain positive/negative factors."""
    platform = str(raw.get("platform") or "xiaohongshu").strip()
    author = str(raw.get("author") or "匿名用户").strip()
    author_id = str(raw.get("author_id") or "").strip()
    post_id = str(raw.get("post_id") or "").strip()
    post_title = str(raw.get("post_title") or "").strip()
    post_url = str(raw.get("post_url") or "").strip()
    comment = str(raw.get("comment") or "").strip()
    prev_comment = str(raw.get("prev_comment") or "").strip()
    next_comment = str(raw.get("next_comment") or "").strip()
    comment_time = str(raw.get("comment_time") or "").strip()
    captured_at = str(raw.get("captured_at") or utc_now_iso()).strip()

    full_text = "\n".join(part for part in (post_title, prev_comment, comment, next_comment) if part)
    lower_comment = comment.lower()
    lower_full = full_text.lower()

    positive: list[str] = []
    negative: list[str] = []

    # 1. Intent (0-20)
    intent_hits = [kw for kw in _HIGH_INTENT_KEYWORDS if kw in lower_full]
    weak_hits = [kw for kw in _WEAK_INTENT_KEYWORDS if kw in lower_full]
    intent = 6 + min(10, len(intent_hits) * 4)
    if "?" in comment or "？" in comment:
        intent += 3
    if any(v in comment for v in ("找", "要", "买", "问", "想")):
        intent += 2
    if weak_hits:
        intent -= len(weak_hits) * 6
    intent = _clamp(intent)
    if intent_hits:
        positive.append(f"存在明确求购/咨询意向词（{', '.join(intent_hits[:3])}）")
    elif intent < 14:
        negative.append("评论缺少直接询价、求推荐或联系方式等强意向信号")

    # 2. Budget fit (0-20)
    budget_pos = [kw for kw in _BUDGET_POSITIVE if kw in lower_full]
    budget_neg = [kw for kw in _BUDGET_NEGATIVE if kw in lower_full]
    budget_fit = 10
    if budget_pos:
        budget_fit += min(8, len(budget_pos) * 4)
        positive.append(f"提及预算/付费相关信号（{', '.join(budget_pos[:2])}）")
    else:
        negative.append("未提及具体预算或客单预期，需进一步确认")
    if budget_neg:
        budget_fit -= 8
        negative.append(f"出现低预算/白嫖倾向词（{', '.join(budget_neg[:2])}）")
    if profile.ticket_size and any(tok in lower_full for tok in _split_tokens(profile.ticket_size)):
        budget_fit += 4
    budget_fit = _clamp(budget_fit)

    # 3. Region fit (0-20)
    region_tokens = [tok for tok in _split_tokens(profile.region) if tok not in ("全国", "线上", "远程")]
    if not region_tokens:
        region_fit = 15
        if "全国" in profile.region or "线上" in profile.region:
            positive.append("业务支持全国/线上服务，地域无限制")
        else:
            negative.append("业务画像未限定服务地区，地域分按默认中性计")
    else:
        matched_regions = [tok for tok in region_tokens if tok in full_text]
        other_cities = [city for city in _COMMON_CITIES if city in full_text and city not in region_tokens]
        if matched_regions:
            region_fit = 20
            positive.append(f"地域高度匹配（命中 {matched_regions[0]}）")
        elif other_cities:
            region_fit = 4
            negative.append(f"线索提及地区「{other_cities[0]}」不在目标服务区（{profile.region}）内")
        else:
            region_fit = 10
            negative.append(f"未在原帖或评论中说明地区，无法确认是否位于{profile.region}")

    # 4. Urgency (0-20)
    urg_high = [kw for kw in _URGENCY_HIGH if kw in lower_full]
    urg_low = [kw for kw in _URGENCY_LOW if kw in lower_full]
    urgency = 10
    if urg_high:
        urgency += min(10, len(urg_high) * 5)
        positive.append(f"时间紧迫度高（{', '.join(urg_high[:2])}）")
    elif urg_low:
        urgency = 4
        negative.append(f"明确处于观望/延后状态（{urg_low[0]}）")
    else:
        negative.append("未体现明确时间节点，紧迫度一般")
    urgency = _clamp(urgency)

    # 5. Trust & Reach (0-20) + Excluded customer check
    keyword_pool = list(dict.fromkeys(
        list(profile.keywords)
        + _split_tokens(profile.what)
        + _split_tokens(profile.who)
        + list(profile.pain_points)
    ))
    keyword_hits = [kw for kw in keyword_pool if kw and kw.lower() in lower_full]
    trust_reach = 6
    if len(comment) >= 12:
        trust_reach += 4
    if len(comment) >= 28:
        trust_reach += 2
    if keyword_hits:
        trust_reach += min(8, len(keyword_hits) * 4)
        positive.append(f"精准命中业务关键词（{', '.join(keyword_hits[:3])}）")
    else:
        negative.append("与业务画像核心关键词匹配度有限")

    excluded_hits = [ex for ex in profile.excluded_customers if ex and ex.lower() in lower_full]
    if excluded_hits:
        trust_reach = max(0, trust_reach - 12)
        negative.insert(0, f"命中排除客户条件（{', '.join(excluded_hits[:2])}），已自动压低评分")

    trust_reach = _clamp(trust_reach)

    dimensions = ScoreDimensions(
        intent=intent,
        budget_fit=budget_fit,
        region_fit=region_fit,
        urgency=urgency,
        trust_reach=trust_reach,
    )
    total_score = intent + budget_fit + region_fit + urgency + trust_reach
    if excluded_hits:
        total_score = min(total_score, 35)
    total_score = max(0, min(100, total_score))

    if not positive:
        positive.append("具备基础互动上下文，可作为潜客备选观察")
    if total_score < 100 and not negative:
        negative.append("信息尚不完整，部分维度未拿满")

    summary_reason = positive[0]
    if negative:
        summary_reason = f"{positive[0]}；扣分点：{negative[0]}"

    lead_id = _make_lead_id(raw)
    draft_ctx = {
        "author": author,
        "comment": comment,
        "post_title": post_title,
        "platform": platform,
    }
    return ScoredLead(
        lead_id=lead_id,
        run_id=run_id or str(raw.get("run_id") or ""),
        platform=platform,
        author=author,
        author_id=author_id,
        post_id=post_id,
        post_title=post_title,
        post_url=post_url,
        comment=comment,
        prev_comment=prev_comment,
        next_comment=next_comment,
        comment_time=comment_time,
        captured_at=captured_at,
        keyword_hits=keyword_hits,
        dimensions=dimensions,
        total_score=total_score,
        tier=_tier_for_score(total_score),
        positive_reasons=positive,
        negative_reasons=negative,
        summary_reason=summary_reason,
        suggested_drafts=generate_all_drafts(draft_ctx, profile),
    )


def score_batch(raw_items: list[dict[str, Any]], profile: BusinessProfile, run_id: str = "") -> list[ScoredLead]:
    """Score a batch of raw leads and sort descending by `total_score`."""
    scored = [score_lead(item, profile, run_id=run_id) for item in raw_items]
    scored.sort(key=lambda item: item.total_score, reverse=True)
    return scored
