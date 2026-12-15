"""Бизнес-правила магазина онлайн-курсов (источник истины — Python и docs/rules.md)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping

from app.config import (
    CERT_MIN_PROGRESS_INCLUSIVE,
    REFUND_MAX_PROGRESS_EXCLUSIVE,
    REFUND_MIN_PAID_DATE,
    REFUND_TRANSFER_DAYS,
    get_business_date,
)

NEUTRAL_ORDER_NOT_FOUND_MSG = "Заказ не найден среди заказов указанного покупателя."


@dataclass(frozen=True)
class RefundDecision:
    """Результат проверки права на возврат средств."""

    allowed: bool
    refund_amount: int
    reason: str
    rule_code: str
    integrity_error: bool = False
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CertificateDecision:
    """Результат проверки права на выдачу сертификата."""

    allowed: bool
    reason: str
    rule_code: str
    already_issued: bool = False
    issued_at: str | None = None
    integrity_error: bool = False


def normalize_email(email: str) -> str:
    """Приводит email к единому виду: удаляет пробелы по краям и переводит в нижний регистр."""
    return email.strip().lower()


def calculate_refund_amount(order: Mapping[str, Any]) -> int:
    """Сумма возврата всегда равна фактически уплаченной сумме заказа, а не цене курса."""
    return int(order["amount"])


def detect_order_integrity_issues(
    order: Mapping[str, Any],
    refund: Mapping[str, Any] | None,
    certificate: Mapping[str, Any] | None,
) -> list[str]:
    """Ищет противоречия между статусом заказа и записями в refunds/certificates.

    При обнаружении противоречия операция блокируется без автоматического исправления базы.
    """
    issues: list[str] = []
    status = order["status"]

    if status == "refunded" and refund is None:
        issues.append(
            "Ошибка целостности данных: статус заказа 'refunded', "
            "но запись в таблице refunds отсутствует."
        )
    if status != "refunded" and refund is not None:
        issues.append(
            f"Ошибка целостности данных: статус заказа '{status}', "
            "но в таблице refunds уже существует возврат."
        )
    if refund is not None and int(refund["amount"]) != int(order["amount"]):
        issues.append(
            "Ошибка целостности данных: сумма возврата в таблице refunds "
            "не совпадает с суммой заказа."
        )
    # A certificate issued while paid may remain recorded after a permitted refund.
    # The teacher rules forbid *issuing* after refund but do not specify revocation.
    if status == "cancelled" and certificate is not None:
        issues.append(
            f"Ошибка целостности данных: статус заказа '{status}', "
            "но в таблице certificates уже существует запись о сертификате."
        )
    return issues


def check_course_date_status_consistency(
    course_start_date: str,
    course_status: str,
    business_date: date | None = None,
) -> list[str]:
    """Фиксирует несогласованность между start_date и courses.status как предупреждение."""
    effective_date = get_business_date(business_date)
    start_date = date.fromisoformat(course_start_date)
    warnings: list[str] = []

    if start_date > effective_date and course_status != "open":
        warnings.append(
            f"Предупреждение: дата старта курса {start_date.isoformat()} позже "
            f"{effective_date.isoformat()}, но статус курса '{course_status}'."
        )
    elif start_date <= effective_date and course_status == "open":
        warnings.append(
            f"Предупреждение: дата старта курса {start_date.isoformat()} уже наступила "
            f"(<= {effective_date.isoformat()}), но статус курса всё ещё 'open'."
        )
    return warnings


def check_refund_eligibility(
    order: Mapping[str, Any] | None,
    refund: Mapping[str, Any] | None = None,
    certificate: Mapping[str, Any] | None = None,
    email: str | None = None,
    business_date: date | None = None,
) -> RefundDecision:
    """Проверяет возможность возврата строго по порядку из правил магазина."""
    # 1–2. Существование заказа и принадлежность указанному email.
    if order is None:
        return RefundDecision(
            allowed=False,
            refund_amount=0,
            reason=NEUTRAL_ORDER_NOT_FOUND_MSG,
            rule_code="ORDER_NOT_FOUND",
        )
    if email is not None and normalize_email(order["customer_email"]) != normalize_email(email):
        return RefundDecision(
            allowed=False,
            refund_amount=0,
            reason=NEUTRAL_ORDER_NOT_FOUND_MSG,
            rule_code="ORDER_NOT_FOUND",
        )

    # 3. Проверка целостности до любых разрешений.
    issues = detect_order_integrity_issues(order, refund, certificate)
    if issues:
        return RefundDecision(
            allowed=False,
            refund_amount=0,
            reason="; ".join(issues),
            rule_code="DATA_INTEGRITY_ERROR",
            integrity_error=True,
        )

    # 4. Проверка статуса заказа и отсутствия повторного возврата.
    status = order["status"]
    if status == "cancelled":
        return RefundDecision(
            allowed=False,
            refund_amount=0,
            reason="Заказ отменён и не был оплачен, возвращать нечего.",
            rule_code="ORDER_CANCELLED",
        )
    if status == "refunded":
        return RefundDecision(
            allowed=False,
            refund_amount=0,
            reason=(
                f"Возврат по этому заказу уже был оформлен {refund['created_at']} "
                f"на сумму {refund['amount']} ₽. Повторный возврат невозможен."
            ),
            rule_code="ALREADY_REFUNDED",
        )
    if status != "paid":
        return RefundDecision(
            allowed=False,
            refund_amount=0,
            reason=f"Возврат недоступен для заказа со статусом '{status}'.",
            rule_code="INVALID_ORDER_STATUS",
        )

    # 5–6. Дата начала курса и условия возврата.
    effective_date = get_business_date(business_date)
    start_date = date.fromisoformat(order["course_start_date"])
    paid_date = date.fromisoformat(order["created_at"])
    progress_pct = int(order["progress_pct"])
    refund_amount = calculate_refund_amount(order)
    warnings = check_course_date_status_consistency(
        course_start_date=order["course_start_date"],
        course_status=order["course_status"],
        business_date=effective_date,
    )

    # Случай 1: курс ещё не начался -> полный возврат в любой момент.
    if start_date > effective_date:
        return RefundDecision(
            allowed=True,
            refund_amount=refund_amount,
            reason=(
                f"Курс ещё не начался (старт {start_date.isoformat()}). "
                f"Разрешён полный возврат {refund_amount} ₽; деньги поступят на карту "
                f"в течение {REFUND_TRANSFER_DAYS}."
            ),
            rule_code="ELIGIBLE_BEFORE_START",
            warnings=warnings,
        )

    # Случай 2: курс уже начался -> оплата >= 2026-12-01 и прогресс < 30%.
    paid_ok = paid_date >= REFUND_MIN_PAID_DATE
    progress_ok = progress_pct < REFUND_MAX_PROGRESS_EXCLUSIVE
    if paid_ok and progress_ok:
        return RefundDecision(
            allowed=True,
            refund_amount=refund_amount,
            reason=(
                f"Курс уже начался, но заказ оплачен {paid_date.isoformat()} "
                f"(не ранее {REFUND_MIN_PAID_DATE.isoformat()}) и пройдено {progress_pct}% "
                f"(меньше {REFUND_MAX_PROGRESS_EXCLUSIVE}%). Разрешён возврат {refund_amount} ₽; "
                f"деньги поступят на карту в течение {REFUND_TRANSFER_DAYS}."
            ),
            rule_code="ELIGIBLE_AFTER_START",
            warnings=warnings,
        )

    # Случай 3: условия возврата не выполнены.
    failure_reasons: list[str] = []
    if not paid_ok:
        failure_reasons.append(
            f"заказ оплачен {paid_date.isoformat()}, то есть до {REFUND_MIN_PAID_DATE.isoformat()}"
        )
    if not progress_ok:
        failure_reasons.append(
            f"пройдено {progress_pct}% курса (для возврата нужно строго меньше "
            f"{REFUND_MAX_PROGRESS_EXCLUSIVE}%)"
        )

    return RefundDecision(
        allowed=False,
        refund_amount=0,
        reason=(
            f"Курс уже начался (старт {start_date.isoformat()}), поэтому возврат невозможен: "
            + " и ".join(failure_reasons)
            + "."
        ),
        rule_code="REFUND_NOT_ELIGIBLE",
        warnings=warnings,
    )


def check_certificate_eligibility(
    order: Mapping[str, Any] | None,
    refund: Mapping[str, Any] | None = None,
    certificate: Mapping[str, Any] | None = None,
    email: str | None = None,
) -> CertificateDecision:
    """Проверяет возможность выдачи сертификата по правилам магазина."""
    if order is None:
        return CertificateDecision(
            allowed=False,
            reason=NEUTRAL_ORDER_NOT_FOUND_MSG,
            rule_code="ORDER_NOT_FOUND",
        )
    if email is not None and normalize_email(order["customer_email"]) != normalize_email(email):
        return CertificateDecision(
            allowed=False,
            reason=NEUTRAL_ORDER_NOT_FOUND_MSG,
            rule_code="ORDER_NOT_FOUND",
        )

    issues = detect_order_integrity_issues(order, refund, certificate)
    if issues:
        return CertificateDecision(
            allowed=False,
            reason="; ".join(issues),
            rule_code="DATA_INTEGRITY_ERROR",
            integrity_error=True,
        )

    status = order["status"]
    if status == "cancelled":
        return CertificateDecision(
            allowed=False,
            reason="Заказ отменён, сертификат выдать нельзя.",
            rule_code="ORDER_CANCELLED",
        )
    if status == "refunded":
        return CertificateDecision(
            allowed=False,
            reason="По заказу оформлен возврат, сертификат выдать нельзя.",
            rule_code="ORDER_REFUNDED",
        )
    if status != "paid":
        return CertificateDecision(
            allowed=False,
            reason=f"Сертификат недоступен для заказа со статусом '{status}'.",
            rule_code="INVALID_ORDER_STATUS",
        )

    if certificate is not None:
        return CertificateDecision(
            allowed=False,
            reason=f"Сертификат по этому заказу уже выдан {certificate['created_at']}.",
            rule_code="ALREADY_ISSUED",
            already_issued=True,
            issued_at=str(certificate["created_at"]),
        )

    progress_pct = int(order["progress_pct"])
    if progress_pct >= CERT_MIN_PROGRESS_INCLUSIVE:
        return CertificateDecision(
            allowed=True,
            reason=(
                f"Заказ оплачен и пройдено {progress_pct}% курса "
                f"(требуется не менее {CERT_MIN_PROGRESS_INCLUSIVE}%). Сертификат можно выдать."
            ),
            rule_code="ELIGIBLE_CERTIFICATE",
        )

    return CertificateDecision(
        allowed=False,
        reason=(
            f"Пройдено {progress_pct}% курса. Для выдачи сертификата "
            f"нужно пройти не менее {CERT_MIN_PROGRESS_INCLUSIVE}%."
        ),
        rule_code="PROGRESS_BELOW_THRESHOLD",
    )
