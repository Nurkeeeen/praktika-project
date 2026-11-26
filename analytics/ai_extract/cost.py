"""ЗС 12: стоимость AI-функции «письмо → форма вакансии» на бумаге: API vs своя модель, сценарий ×10, точка безубыточности.

Токены — измерены токенизатором открытой модели (Qwen2.5) в прогоне eval: у Claude токенизатор другой, поэтому
считаем с поправкой tok_factor и показываем чувствительность. Цены — официальные страницы, дата обращения 26.11.2026.
Запуск: python analytics/ai_extract/cost.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "finance"))
import tco_model as m  # noqa: E402  ставки труда из ЛЗ 3

SOURCES = {
    "A1": "Anthropic, Pricing — https://platform.claude.com/docs/en/about-claude/pricing (26.11.2026): Claude Haiku 5.5 "
          "$0.10 / $0.50 за 1 млн входных/выходных токенов (промпт до 100 тыс.), Claude Sonnet 5.5 $2 / $10, Batch API −50 %",
    "N1": "Национальный банк РК, официальный курс на 26.11.2026: 1 USD = 458,57 ₸ — "
          "https://nationalbank.kz/ru/exchangerates/ezhednevnye-oficialnye-rynochnye-kursy-valyut",
    "H2": "Hoster.kz, облачные серверы — https://hoster.kz/cloud/vps/ (26.11.2026): Cloud 4-8-100 (4 vCPU, 8 ГБ, "
          "100 ГБ NVMe) 18 240 ₸/мес; Cloud 8-16-200 — 36 480 ₸/мес; НДС на странице не указан",
    "Q1": "Qwen2.5-1.5B/0.5B-Instruct GGUF — https://huggingface.co/Qwen (лицензия Apache 2.0, бесплатно); "
          "llama.cpp — https://github.com/ggml-org/llama.cpp (MIT)",
}
USD_KZT = 458.57
PRICES = {"Claude Haiku 5.5": (0.10, 0.50), "Claude Sonnet 5.5": (2.00, 10.00)}  # $ за 1 млн токенов [A1]
P = {
    "emails_month": 25,        # [C1] писем с вакансиями в месяц — уточнить у методиста по почте за семестр
    "scale": 10,               # сценарий ×10 по заданию: подключение других факультетов и колледжей
    "tok_factor": 1.3,         # [C2] токенов у Claude относительно Qwen для того же русского текста (оценка)
    "vps": 18_240,             # [H2] Cloud 4-8-100 под модель 1.5B (~1,1 ГБ) с запасом памяти
    "vps_admin_h": 1,          # [C3] ч/мес ИТ-отдела на обновление модели и сервера
    "manual_min": 4.0,         # [C4] минут на ручной ввод вакансии из письма — замерить на 5 письмах
    "assisted_min": 1.5,       # [C4] минут на проверку и правку предзаполненной формы
}
ASSUMPTIONS = {
    "C1": "25 писем с вакансиями в месяц (≈ 300 в год) — оценка по демо-базе и карточке проекта; проверить по почте.",
    "C2": "Токенизатор Claude даёт ≈ 1,3× токенов Qwen на русском тексте — оценка; точное число даст count_tokens API. "
          "Чувствительность: ×1 и ×2.",
    "C3": "1 час в месяц ИТ-отдела на свою модель (обновления, мониторинг), по ставке ЛЗ 3.",
    "C4": "Ручной ввод — 4 мин, проверка предзаполненной формы — 1,5 мин; оба числа замерить секундомером на 5 письмах.",
}


def tokens() -> dict:
    """Средние токены на письмо из прогонов eval (токенизатор Qwen2.5)."""
    rs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "docs" / "ai-feature")
                                                                     .glob("eval-results-*.json"))]
    r = rs[-1]
    return {"prompt": r["tokens"]["prompt_mean"], "completion": r["tokens"]["completion_mean"]}


def api_cost_per_email(model: str, factor: float | None = None) -> float:
    t, f = tokens(), P["tok_factor"] if factor is None else factor
    pin, pout = PRICES[model]
    return (t["prompt"] * f * pin + t["completion"] * f * pout) / 1e6 * USD_KZT


def self_hosted_month() -> float:
    return P["vps"] + P["vps_admin_h"] * m.RATE_DEV


def value_per_email() -> float:
    """Сэкономленное время методиста на одном письме, ₸ (если поля верные; при ошибках экономия меньше)."""
    return (P["manual_min"] - P["assisted_min"]) / 60 * m.RATE_EDU


def table() -> list[dict]:
    rows = []
    for name, n in [("Сейчас", P["emails_month"]), (f"×{P['scale']}", P["emails_month"] * P["scale"])]:
        rows.append({
            "scenario": name, "emails": n,
            **{f"{k} (API)": api_cost_per_email(k) * n for k in PRICES},
            "Своя модель на VPS": self_hosted_month(),
            "Без AI (правила)": 0.0,
            "Ценность сэкономленного времени": value_per_email() * n,
        })
    return rows


def break_even() -> dict:
    """Сколько писем в месяц нужно, чтобы своя модель стала дешевле API, и чтобы окупилась временем методиста."""
    return {model: self_hosted_month() / api_cost_per_email(model) for model in PRICES} | {
        "self_hosted_vs_time_value": self_hosted_month() / value_per_email()}


if __name__ == "__main__":
    print("Токены на письмо (Qwen):", tokens())
    for k in PRICES:
        print(f"{k}: {api_cost_per_email(k):.3f} ₸/письмо (×1: {api_cost_per_email(k, 1):.3f}, "
              f"×2: {api_cost_per_email(k, 2):.3f})")
    print(f"Своя модель: {self_hosted_month():,.0f} ₸/мес; ценность письма {value_per_email():.0f} ₸")
    for r in table():
        print(r)
    print({k: round(v) for k, v in break_even().items()})
