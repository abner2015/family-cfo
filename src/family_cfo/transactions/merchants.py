"""Merchant normalization, aliases and learned category mapping.

The goal is to stop re-correcting the same merchant every month:

``财付通-美团外卖（上海店）`` and ``美团外卖`` should be recognized as the
same merchant, and a single user correction should classify future rows.

Normalization is deliberately conservative.  It only strips known payment
platforms, corporate/branch suffixes and punctuation; it never fuzzy-matches
amounts or invents a category.
"""

from __future__ import annotations

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.ids import new_id
from ..database.models import MerchantAlias

# Payment channels / clearing names.  These are prefixes or noise, not merchants.
PLATFORM_PREFIXES = (
    "财付通",
    "微信支付",
    "微信",
    "支付宝",
    "银联",
    "网联",
    "快捷支付",
    "京东支付",
    "抖音支付",
    "美团支付",
    "拼多多支付",
    "拉卡拉",
)

PLATFORM_NOISE = ("财付通", "银联", "网联", "快捷支付", "支付平台")

CORPORATE_SUFFIXES = (
    "官方旗舰店",
    "旗舰店",
    "专卖店",
    "专营店",
    "官方店",
    "直营店",
    "分店",
    "门店",
    "有限责任公司",
    "股份有限公司",
    "有限公司",
    "公司",
    "集团",
)

# Generic words that must never become a learned merchant.
STOPWORDS = {
    "",
    "商户",
    "未知",
    "其他",
    "其它",
    "消费",
    "支付",
    "收款",
    "付款",
    "转账",
    "还款",
    "充值",
    "提现",
    "退款",
    "银联",
    "网联",
    "财付通",
    "支付宝",
    "微信",
    "微信支付",
    "快捷支付",
    "pos",
    "unknown",
    "n/a",
    "na",
    "none",
}

_BRANCH_RE = re.compile(r"[（(【\[].*?[）)】\]]")
_LONG_DIGITS_RE = re.compile(r"\d{6,}")
_NON_WORD_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")
_TRAILING_BRANCH_STORE_RE = re.compile(r"(?:[\u4e00-\u9fff]{2,4})店$")
_STORE_WORDS = ("便利店", "药店", "超市", "商场", "专卖店", "旗舰店", "门店")


def normalize_merchant(raw: str | None) -> str:
    """Normalize a counterparty/description to a stable merchant key."""
    if not raw:
        return ""
    text = unicodedata.normalize("NFKC", str(raw)).strip().lower()
    if not text:
        return ""

    # Drop channel prefixes like "财付通-" or "支付宝:".
    changed = True
    while changed:
        changed = False
        for prefix in PLATFORM_PREFIXES:
            if text.startswith(prefix):
                stripped = text[len(prefix) :].lstrip(" -_:：/|·")
                if stripped != text:
                    text = stripped
                    changed = True

    for noise in PLATFORM_NOISE:
        text = text.replace(noise, "")

    # Branch / location in brackets: 星巴克(国贸店) -> 星巴克
    text = _BRANCH_RE.sub("", text)
    # Trailing branch store: 美团外卖上海店 -> 美团外卖 (never strip 药店/便利店)
    if len(text) > 5 and not text.endswith(_STORE_WORDS):
        text = _TRAILING_BRANCH_STORE_RE.sub("", text)

    changed = True
    while changed:
        changed = False
        for suffix in CORPORATE_SUFFIXES:
            if text.endswith(suffix) and len(text) > len(suffix):
                text = text[: -len(suffix)]
                changed = True

    # Order numbers / long card fragments are not part of the merchant name.
    text = _LONG_DIGITS_RE.sub("", text)
    text = _NON_WORD_RE.sub("", text)
    return text.strip()


def is_learnable_merchant(raw: str | None) -> bool:
    normalized = normalize_merchant(raw)
    if normalized in STOPWORDS:
        return False
    if len(normalized) < 2:
        return False
    if normalized.isdigit():
        return False
    return True


def display_merchant(raw: str | None, fallback: str = "未命名商户") -> str:
    normalized = normalize_merchant(raw)
    return normalized or fallback


def list_aliases(
    session: Session, household_id: str, *, active_only: bool = True
) -> list[MerchantAlias]:
    stmt = select(MerchantAlias).where(MerchantAlias.household_id == household_id)
    if active_only:
        stmt = stmt.where(MerchantAlias.is_active.is_(True))
    return list(
        session.scalars(
            stmt.order_by(MerchantAlias.hit_count.desc(), MerchantAlias.canonical_name.asc())
        )
    )


def find_alias(
    session: Session,
    household_id: str,
    raw: str | None,
    *,
    aliases: list[MerchantAlias] | None = None,
) -> MerchantAlias | None:
    """Find an exact pattern or a conservative canonical-name match."""
    normalized = normalize_merchant(raw)
    if not normalized:
        return None
    candidates = aliases if aliases is not None else list_aliases(session, household_id)
    for alias in candidates:
        if alias.pattern == normalized:
            return alias

    best: tuple[int, MerchantAlias] | None = None
    for alias in candidates:
        canonical = normalize_merchant(alias.canonical_name)
        if not canonical or canonical in STOPWORDS:
            continue
        if normalized == canonical:
            score = 1000 + len(canonical)
        elif (
            len(canonical) >= 2
            and len(normalized) >= 2
            and (canonical in normalized or normalized in canonical)
        ):
            score = len(canonical)
        else:
            continue
        if best is None or score > best[0]:
            best = (score, alias)
    return best[1] if best else None


def learn_alias(
    session: Session,
    household_id: str,
    raw: str | None,
    *,
    category_id: str | None = None,
    canonical: str | None = None,
    source: str = "manual",
) -> tuple[MerchantAlias | None, bool]:
    """Upsert a learned alias. Returns ``(alias, created)``."""
    pattern = normalize_merchant(raw)
    if not is_learnable_merchant(raw):
        return None, False

    existing = session.scalar(
        select(MerchantAlias).where(
            MerchantAlias.household_id == household_id,
            MerchantAlias.pattern == pattern,
        )
    )
    if existing is not None:
        if category_id is not None:
            existing.category_id = category_id
        if canonical:
            normalized_canonical = normalize_merchant(canonical)
            if normalized_canonical:
                existing.canonical_name = normalized_canonical
        existing.raw_example = (raw or "")[:255]
        existing.is_active = True
        existing.source = source
        session.flush()
        return existing, False

    matched = find_alias(session, household_id, raw)
    normalized_canonical = normalize_merchant(canonical) if canonical else ""
    if not normalized_canonical and matched is not None:
        normalized_canonical = matched.canonical_name
    if not normalized_canonical:
        normalized_canonical = pattern

    alias = MerchantAlias(
        id=new_id("merchant_alias"),
        household_id=household_id,
        pattern=pattern,
        canonical_name=normalized_canonical,
        category_id=category_id,
        raw_example=(raw or "")[:255],
        source=source,
        is_active=True,
    )
    session.add(alias)
    session.flush()
    return alias, True
