"""ЛЗ 8: бюджет эксплуатации на 12 месяцев, юнит-экономика и 3-летнее сравнение вариантов размещения.

Ставки труда и выгода берутся из модели ЛЗ 3 (tco_model.py), чтобы цифры не расходились между лабораторными.
Запуск: python finance/budget_model.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tco_model as m  # noqa: E402

MONTHS = 12
HOURS_PER_MONTH = 730  # часов в месяце для почасовых тарифов облака

# ---------------------------------------------------------------- источники цен (дата обращения 26.11.2026)
SOURCES = {
    "H1": "Hoster.kz, облачные серверы: Cloud 1-2-50 — 4 800 ₸/мес, Cloud 1-1-25 — 3 100 ₸/мес — "
          "hoster.kz/cloud/vps/ (ЛЗ 3, S3)",
    "Y1": "Yandex Cloud, «Тарифы Yandex Cloud KZ» (PDF, ноябрь 2025), колонка «Цена с НДС с 01.01.2026», ₸/час — "
          "storage.yandexcloud.net/cloud-www-assets/blog-assets/ru/posts/2025/11/vat-changes-kz-2025/",
    "P1": "PS Cloud, «Изменения в стоимости услуг с 1 октября 2025 года»: CPU 5 440 ₸/мес, RAM 1 450 ₸/мес за ГБ, "
          "SSD 86 ₸/мес за ГБ, цены с НДС — ps.kz/ru/news/new-tariff-2025",
    "D1": "Сервер Dell PowerEdge T150 (Xeon E-2324G, 16 ГБ): 484 430 ₸ с НДС — itmag.kz (на дату обращения «нет в "
          "наличии»); 574 332 ₸ — ants.kz",
    "E1": "Тариф на электроэнергию для юрлиц, Алматы, с 12.09.2026: 50,03 ₸/кВт·ч с НДС — "
          "esalmaty.kz/ru/business-tariffs",
}

# Yandex Cloud KZ: в PDF два прайса по 14 страниц без заголовков; базой берём более дорогой, второй — нижняя граница
YC = {"base": {"vcpu20": 3.6250, "ram_gb": 2.3304, "ssd_gb": 0.1371, "ip": 2.0196, "snapshot_gb": 0.0360},
      "low": {"vcpu20": 2.4609, "ram_gb": 1.5660, "ssd_gb": 0.0925, "ip": 1.3423, "snapshot_gb": 0.0360}}

P = {
    "vps_prod": 4_800, "vps_backup": 3_100,          # [H1]
    "support_h": 4,                                  # ч/мес поддержки ИТ-отделом (ЛЗ 3, A10)
    "retraining_h_year": 15,                         # обучение новых кураторов (ЛЗ 3, A9)
    "migration_h": 16, "training_h": 30,             # разово в первый месяц (ЛЗ 3, A8 и A9)
    "reserve": 0.10,                                 # [B1] резерв на непредвиденное
    "mau": 215,                                      # [B2] активных в месяц: ~200 студентов + 15 сотрудников
    "var_per_user": 5,                               # [B3] ₸/мес на пользователя: письма, место в БД и копиях
    "server_price": 484_430, "server_years": 3,      # [D1] покупка и срок службы
    "server_kw": 0.10, "kwh_price": 50.03,           # [B4] средняя мощность сервера 100 Вт; [E1]
    "own_admin_extra_h": 2,                          # [B5] ч/мес на «железо»: обновления BIOS, диски, ИБП
    "yc_vcpu": 2, "yc_ram": 2, "yc_ssd": 50, "yc_snap": 50,   # [B6] минимальная ВМ Yandex Cloud: 2 vCPU 20 %
}

ASSUMPTIONS = {
    "B1": "Резерв 10 % на непредвиденные расходы эксплуатации.",
    "B2": "В среднем 215 активных пользователей в месяц: около 200 студентов (пики в сентябре–октябре и "
          "феврале–марте) и 15 сотрудников. Проверим по журналу входов после запуска.",
    "B3": "Переменные затраты — 5 ₸ на пользователя в месяц (письма через почту вуза бесплатны, место в БД и "
          "копиях копеечное).",
    "B4": "Сервер в среднем потребляет 100 Вт круглосуточно.",
    "B5": "Своё «железо» добавляет 2 ч/мес работы ИТ-отдела.",
    "B6": "У Yandex Cloud минимальная ВМ — 2 vCPU с долей 20 %; берём 2 ГБ RAM, 50 ГБ SSD, публичный IP и "
          "снимок диска.",
    "B7": "Ценность для одного пользователя = месячная выгода из ЛЗ 3 / активные пользователи (≈ 186 ₸). Это верхняя "
          "оценка: выгода в ЛЗ 3 посчитана на один карьерный центр.",
}


def monthly_items() -> list[tuple[str, float, str]]:
    support = P["support_h"] * m.RATE_DEV
    retraining = P["retraining_h_year"] * m.RATE_EDU / 12
    return [
        ("Сервер приложения: VPS hoster.kz Cloud 1-2-50", P["vps_prod"], "H1"),
        ("Резервные копии и мониторинг: VPS Cloud 1-1-25 + Uptime Kuma", P["vps_backup"], "H1"),
        ("Домен, TLS, почта: поддомен и почта вуза, Let's Encrypt", 0.0, "ADR-002"),
        ("Поддержка ИТ-отдела, 4 ч/мес", support, "ЛЗ 3 A10"),
        ("Обучение новых кураторов, 15 ч/год", retraining, "ЛЗ 3 A9"),
    ]


def monthly_total() -> float:
    base = sum(v for _, v, _ in monthly_items())
    return base * (1 + P["reserve"])


def one_time() -> list[tuple[str, float]]:
    return [("Перенос данных из Excel, 16 ч", P["migration_h"] * m.RATE_DEV),
            ("Обучение методистов и кураторов, 30 ч", P["training_h"] * m.RATE_EDU)]


def budget_12m() -> dict:
    monthly = monthly_total()
    months = [monthly + (sum(v for _, v in one_time()) if i == 0 else 0) for i in range(MONTHS)]
    return {"monthly": monthly, "months": months, "total": sum(months),
            "one_time": sum(v for _, v in one_time())}


def unit_economics() -> dict:
    fixed = monthly_total()
    value_per_user = m.annual_benefit() / 12 / P["mau"]
    margin = value_per_user - P["var_per_user"]
    return {"cost_per_user": fixed / P["mau"] + P["var_per_user"], "value_per_user": value_per_user,
            "break_even_users": fixed / margin if margin > 0 else None, "mau": P["mau"]}


def hosting_3y() -> list[dict]:
    support = P["support_h"] * m.RATE_DEV

    def yc(prices: dict) -> float:
        per_hour = (P["yc_vcpu"] * prices["vcpu20"] + P["yc_ram"] * prices["ram_gb"] + P["yc_ssd"] * prices["ssd_gb"]
                    + prices["ip"] + P["yc_snap"] * prices["snapshot_gb"])
        return per_hour * HOURS_PER_MONTH

    ps_cloud = 1 * 5_440 + 2 * 1_450 + 50 * 86
    own_monthly = (P["server_kw"] * 24 * 365 / 12 * P["kwh_price"]
                   + P["own_admin_extra_h"] * m.RATE_DEV + P["vps_backup"])
    rows = [
        {"name": "Публичное облако Yandex Cloud KZ (2 vCPU 20 %, 2 ГБ, 50 ГБ SSD, IP, снимок)", "source": "Y1",
         "one_time": 0.0, "monthly": yc(YC["base"]) + support, "low": yc(YC["low"]) + support},
        {"name": "Публичное облако PS Cloud (1 CPU, 2 ГБ, 50 ГБ SSD)", "source": "P1",
         "one_time": 0.0, "monthly": ps_cloud + support},
        {"name": "Своя инфраструктура: сервер вуза Dell T150 + электричество + копии", "source": "D1, E1",
         "one_time": P["server_price"], "monthly": own_monthly + support},
        {"name": "Открытый стек на арендованном VPS hoster.kz (рекомендуется)", "source": "H1",
         "one_time": 0.0, "monthly": P["vps_prod"] + P["vps_backup"] + support},
    ]
    for r in rows:
        r["total_3y"] = r["one_time"] + r["monthly"] * 36
        if "low" in r:
            r["total_3y_low"] = r["low"] * 36
    return rows


def fmt(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ") + " ₸"


if __name__ == "__main__":
    b = budget_12m()
    print("Месячные статьи:")
    for n, v, s in monthly_items():
        print(f"  {n}: {fmt(v)} [{s}]")
    print(f"В месяц с резервом: {fmt(b['monthly'])}; разово: {fmt(b['one_time'])}; за 12 мес: {fmt(b['total'])}")
    u = unit_economics()
    print(f"На пользователя в месяц: {fmt(u['cost_per_user'])}; ценность: {fmt(u['value_per_user'])}; "
          f"сходится от {u['break_even_users']:.0f} пользователей")
    for r in hosting_3y():
        extra = f" (нижняя граница {fmt(r['total_3y_low'])})" if "total_3y_low" in r else ""
        print(f"{r['name']}: {fmt(r['monthly'])}/мес, 3 года {fmt(r['total_3y'])}{extra}")
