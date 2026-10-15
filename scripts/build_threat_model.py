"""Модель угроз STRIDE (ЗС 7) для ключевого компонента «Практики»: API заявок и статусов со входом по ссылке.

Из одного описания строит:
- docs/risk/threat-model.json — файл OWASP Threat Dragon v2 (открыть: Threat Dragon → Open existing model);
- docs/risk/threat-model.png — схема потоков данных для отчёта.

Запуск: python scripts/build_threat_model.py [путь к threat-dragon-v2.schema.json для проверки]
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_JSON = ROOT / "docs" / "risk" / "threat-model.json"
OUT_PNG = ROOT / "docs" / "risk" / "threat-model.png"
NS = uuid.UUID("2f1b7a52-6c1e-4c64-9d5e-0a7f3b1c9e10")  # стабильные id между пересборками


def uid(key: str) -> str:
    return str(uuid.uuid5(NS, key))


S, T, R, I, D, E = ("Spoofing", "Tampering", "Repudiation", "Information disclosure", "Denial of service",
                    "Elevation of privilege")
RU = {S: "Подмена", T: "Изменение", R: "Отказ от действий", I: "Раскрытие информации", D: "Отказ в обслуживании",
      E: "Повышение привилегий"}

# Узлы: id, тип, подпись, x, y, доп. свойства
NODES = [
    ("student", "tm.Actor", "Студент\n(браузер)", 20, 60, {}),
    ("staff", "tm.Actor", "Методист,\nкуратор", 20, 300, {}),
    ("hr", "tm.Actor", "HR работодателя\n(ссылка из письма)", 20, 520, {}),
    ("login", "tm.Process", "Вход по\nодноразовой ссылке", 400, 40, {}),
    ("api", "tm.Process", "API заявок\nи статусов", 400, 300, {}),
    ("db", "tm.Store", "База данных:\nстуденты, заявки,\nистория статусов", 680, 300, {"storesCredentials": False}),
    ("logs", "tm.Store", "Журналы\nприложения", 680, 530, {"isALog": True}),
    ("mail", "tm.Actor", "Почтовый сервер\nвуза", 960, 140, {}),
]
# Потоки: id, откуда, куда, подпись, публичная сеть, шифрование, протокол
FLOWS = [
    ("f_login", "student", "login", "e-mail вуза → ссылка, токен", True, True, "HTTPS"),
    ("f_student", "student", "api", "заявка, статус", True, True, "HTTPS"),
    ("f_staff", "staff", "api", "смена статуса, вакансии", True, True, "HTTPS"),
    ("f_hr", "hr", "api", "итог отбора по токену", True, True, "HTTPS"),
    ("f_session", "login", "api", "сессия и роль", False, False, "внутренний вызов"),
    ("f_tokens", "login", "db", "токены входа", False, False, "SQL"),
    ("f_sql", "api", "db", "чтение и запись", False, False, "SQL"),
    ("f_logs", "api", "logs", "события, ошибки", False, False, "файл"),
    ("f_mail_out", "api", "mail", "уведомления", True, True, "SMTP + TLS"),
    ("f_link", "login", "mail", "письмо со ссылкой", True, True, "SMTP + TLS"),
]

# Угрозы: элемент, тип STRIDE, серьёзность, статус, заголовок, описание, мера, связь с RAID/НФТ
THREATS = [
    ("login", S, "High", "Mitigated", "Перехват или повторное использование ссылки входа",
     "Ссылка из письма пересылается или остаётся в истории браузера и даёт вход другому человеку.",
     "Одноразовый токен 128 бит, срок 15 минут, только адреса домена вуза, сессия привязывается к первому переходу.", "R11, NFR-07"),
    ("login", D, "Medium", "Mitigated", "Массовые запросы ссылок входа",
     "Бот запрашивает тысячи ссылок, забивает почтовый ящик вуза и попадает в спам-фильтры.",
     "Не больше 5 запросов в час на адрес и 30 на IP, одинаковый ответ для существующих и несуществующих адресов.", "NFR-03"),
    ("api", S, "High", "Mitigated", "Заявка от имени другого студента",
     "В прототипе student_id передаётся в теле запроса POST /applications — можно подать заявку за любого.",
     "Сделано (ADR-004): student_id берётся только из сессии, поле в запросе игнорируется; тест в CI.", "R17, T01"),
    ("api", T, "High", "Mitigated", "Изменение чужой заявки (IDOR)",
     "PATCH /applications/{id}/status в прототипе доступен без входа — любой может сменить статус.",
     "Сделано: проверка роли и принадлежности заявки на каждом запросе, тесты «чужая роль → 403» (NFR-06).", "R17, NFR-06, T01"),
    ("api", R, "High", "Mitigated", "Подпись действия чужим именем",
     "Поле changed_by приходит из запроса, поэтому журнал статусов можно заполнить от имени методиста.",
     "Сделано: changed_by берётся из сессии, клиент его не передаёт; тест в CI.", "R17, NFR-08, T01"),
    ("api", I, "High", "Mitigated", "Список студентов с телефонами без входа",
     "GET /students отдаёт ФИО, e-mail и телефоны всех студентов любому, кто знает адрес API.",
     "Доступ только методисту и куратору своей кафедры; студент видит только себя; телефон в списках не отдаётся.", "R05, R17, NFR-06"),
    ("api", E, "High", "Mitigated", "Студент вызывает функции методиста",
     "POST /vacancies и смена статусов не проверяют роль вызывающего.",
     "Проверка роли на каждом эндпоинте, матрица тестов «роль × эндпоинт».", "R17, NFR-06, T01"),
    ("api", E, "Low", "Mitigated", "SQL-инъекция через фильтры поиска",
     "Параметры q, city, skill подставляются в SQL-запросы.",
     "Уже сделано: все запросы параметризованы (знаки ? в app/main.py), строки не склеиваются.", "—"),
    ("api", T, "Medium", "Mitigated", "Формулы в выгрузке Excel",
     "Значение вроде =HYPERLINK(...) в поле студента выполнится, когда методист откроет выгрузку для приказа.",
     "Экранировать ячейки, начинающиеся с = + - @, при экспорте (S18).", "S18, NFR-15"),
    ("api", D, "Medium", "Mitigated", "Поток заявок от одного пользователя",
     "Скрипт подаёт сотни заявок и забивает очередь методиста.",
     "Сделано: не больше 10 заявок в сутки на студента, уникальность пары студент–вакансия.", "NFR-01"),
    ("f_student", I, "Medium", "Open", "Перехват данных в открытой сети",
     "Без HTTPS заявки, токены и ПДн можно перехватить в Wi-Fi общежития.",
     "Только HTTPS (TLS 1.2+), HSTS, перенаправление с HTTP.", "NFR-05"),
    ("f_hr", S, "Medium", "Mitigated", "Подбор ссылки работодателя",
     "Короткий или предсказуемый токен в ссылке HR позволяет отметить итог по чужой вакансии.",
     "Случайный токен 128 бит на одну вакансию, срок 30 дней, журнал действий по токену.", "S09"),
    ("db", I, "Medium", "Open", "Утечка резервной копии базы",
     "Дамп базы с ПДн на втором VPS хранится без шифрования.",
     "Шифровать резервные копии, доступ к серверу копий только по ключу, хранение в РК.", "R05, R08, NFR-04"),
    ("db", T, "Medium", "Open", "Правка истории статусов в обход приложения",
     "Администратор сервера может изменить таблицу истории напрямую, и журнал перестанет быть доказательством.",
     "Только добавление записей в историю (без UPDATE/DELETE для учётной записи приложения), ежедневная копия журнала.", "NFR-08"),
    ("logs", I, "Medium", "Open", "Персональные данные в журналах",
     "В логах ошибок оказываются e-mail, телефоны и тела запросов.",
     "Маскирование e-mail и телефонов, JSON-логи без тел запросов, хранение 90 дней.", "R05, NFR-09"),
    ("logs", R, "Low", "Mitigated", "Нет журнала входов",
     "Невозможно доказать, кто и когда входил в систему при разборе инцидента.",
     "Сделано: входы, выходы, неверные ссылки и отказы в доступе пишутся в security_log (без токенов).", "NFR-08"),
    ("f_mail_out", I, "Medium", "Mitigated", "Лишние ПДн в письмах",
     "Уведомления уходят во внешние почтовые ящики и содержат больше данных, чем нужно.",
     "В письме только статус и ссылка на систему, без телефона, GPA и списка других кандидатов.", "R08"),
]

PORTS = {"groups": {side: {"position": side, "attrs": {"circle": {
    "r": 4, "magnet": True, "stroke": "#5F95FF", "strokeWidth": 1, "fill": "#fff", "style": {"visibility": "hidden"}}}}
    for side in ("top", "right", "bottom", "left")}}


def threat_json(i: int, t: tuple) -> dict:
    _, kind, sev, status, title, desc, mit, _ = t
    return {"status": status, "severity": sev, "title": title, "type": kind, "description": desc,
            "mitigation": mit, "modelType": "STRIDE", "id": uid(f"threat-{i}"), "number": i + 1, "score": ""}


def build_model() -> dict:
    by_el: dict[str, list] = {}
    for i, t in enumerate(THREATS):
        by_el.setdefault(t[0], []).append(threat_json(i, t))
    cells, z = [], 1
    for key, typ, label, x, y, extra in NODES:
        shape = {"tm.Actor": "actor", "tm.Process": "process", "tm.Store": "store"}[typ]
        size = {"process": (130, 130), "store": (180, 90), "actor": (170, 80)}[shape]
        threats = by_el.get(key, [])
        data = {"name": label, "description": "", "type": typ, "isTrustBoundary": False, "outOfScope": False,
                "reasonOutOfScope": "", "threats": threats,
                "hasOpenThreats": any(t["status"] == "Open" for t in threats)}
        if typ == "tm.Actor":
            data["providesAuthentication"] = key == "mail"
        if typ == "tm.Store":
            data.update({"isALog": False, "storesCredentials": False, "isEncrypted": False, "isSigned": False})
            data.update(extra)
        attrs = {"text": {"text": label}}
        line = {"stroke": "red" if data["hasOpenThreats"] else "#333333", "strokeWidth": 2.5 if threats else 1,
                "strokeDasharray": None}
        if shape == "store":
            attrs.update({"topLine": line, "bottomLine": line})
        else:
            attrs["body"] = line
        cells.append({"position": {"x": x, "y": y}, "size": {"width": size[0], "height": size[1]}, "attrs": attrs,
                      "visible": True, "shape": shape, "zIndex": z, "id": uid(key),
                      "ports": {**PORTS, "items": [{"group": s, "id": uid(f"{key}-port-{s}")}
                                                   for s in ("top", "right", "bottom", "left")]},
                      "data": data})
        z += 1
    for key, src, dst, label, public, enc, proto in FLOWS:
        threats = by_el.get(key, [])
        data = {"type": "tm.Flow", "name": label, "description": "", "outOfScope": False, "reasonOutOfScope": "",
                "hasOpenThreats": any(t["status"] == "Open" for t in threats), "isBidirectional": False,
                "isEncrypted": enc, "isPublicNetwork": public, "protocol": proto, "threats": threats,
                "isTrustBoundary": False}
        cells.append({"shape": "flow", "attrs": {"line": {"stroke": "red" if data["hasOpenThreats"] else "#333333",
                                                          "targetMarker": {"name": "block"}, "strokeDasharray": None}},
                      "width": 200, "height": 100, "zIndex": z, "connector": "smooth",
                      "labels": [{"markup": [{"tagName": "ellipse", "selector": "labelBody"},
                                             {"tagName": "text", "selector": "labelText"}],
                                  "attrs": {"labelText": {"text": label, "textAnchor": "middle",
                                                          "textVerticalAnchor": "middle"},
                                            "labelBody": {"ref": "labelText", "refRx": "50%", "refRy": "60%",
                                                          "fill": "#fff", "strokeWidth": 0}}, "position": 0.5}],
                      "data": data, "id": uid(key), "source": {"cell": uid(src)}, "target": {"cell": uid(dst)},
                      "vertices": []})
        z += 1
    for key, label, x in [("b_internet", "Интернет | сервер в РК (hoster.kz)", 300),
                          ("b_mail", "Сервер в РК | почта вуза", 900)]:
        cells.append({"shape": "trust-boundary-curve", "attrs": {"line": {"targetMarker": "", "sourceMarker": ""}},
                      "width": 200, "height": 100, "zIndex": z, "connector": "smooth",
                      "labels": [{"markup": [{"tagName": "ellipse", "selector": "labelBody"},
                                             {"tagName": "text", "selector": "labelText"}],
                                  "attrs": {"labelText": {"text": label, "textAnchor": "middle",
                                                          "textVerticalAnchor": "middle"},
                                            "labelBody": {"ref": "labelText", "refRx": "50%", "refRy": "60%",
                                                          "fill": "#fff", "strokeWidth": 0}, "text": {"text": label}},
                                  "position": {"distance": 0.5, "args": {"keepGradient": True,
                                                                         "ensureLegibility": True}}}],
                      "data": {"type": "tm.Boundary", "name": label, "description": "", "isTrustBoundary": True,
                               "hasOpenThreats": False},
                      "id": uid(key), "source": {"x": x, "y": 0}, "target": {"x": x, "y": 680}, "vertices": []})
        z += 1
    return {
        "version": "2.3.0",
        "summary": {"title": "Практика: API заявок и статусов", "owner": "Зият Нұркен",
                    "description": "STRIDE-модель ключевого компонента: вход по одноразовой ссылке, API заявок и "
                                   "смены статусов, база данных и журналы. ЗС 7, курс «Управление IT-проектами».",
                    "id": 0},
        "detail": {"contributors": [{"name": "Бекмағанбет Әлібек"}, {"name": "Зият Нұркен"}],
                   "diagrams": [{"version": "2.3.0", "title": "API заявок и статусов", "description": "",
                                 "thumbnail": "./public/content/images/thumbnail.stride.jpg", "diagramType": "STRIDE",
                                 "id": 0, "cells": cells}],
                   "diagramTop": 1, "reviewer": "", "threatTop": len(THREATS)},
    }


def draw_png(path: Path) -> None:
    import math

    from PIL import Image, ImageDraw

    sys.path.insert(0, str(ROOT / "scripts"))
    from build_story_map import font

    k = 1.4
    img = Image.new("RGB", (int(1180 * k), int(720 * k)), "white")
    g = ImageDraw.Draw(img)
    pos = {}
    open_count: dict[str, int] = {}
    for t in THREATS:
        if t[3] == "Open":
            open_count[t[0]] = open_count.get(t[0], 0) + 1
    for key, typ, label, x, y, _ in NODES:
        w, h = {"tm.Process": (130, 130), "tm.Store": (180, 90), "tm.Actor": (170, 80)}[typ]
        x0, y0, x1, y1 = x * k, (y + 30) * k, (x + w) * k, (y + 30 + h) * k
        pos[key] = (x0, y0, x1, y1)
        red = open_count.get(key, 0) > 0
        col = "#c92a2a" if red else "#495057"
        if typ == "tm.Actor":
            g.rectangle([x0, y0, x1, y1], outline=col, width=3, fill="#f8f9fa")
        elif typ == "tm.Process":
            g.ellipse([x0, y0, x1, y1], outline=col, width=3, fill="#fff5f5" if red else "#f8f9fa")
        else:
            g.line([x0, y0, x1, y0], fill=col, width=3)
            g.line([x0, y1, x1, y1], fill=col, width=3)
        g.multiline_text(((x0 + x1) / 2, (y0 + y1) / 2), label, font=font(16), fill="#212529", anchor="mm",
                         align="center", spacing=3)
        if open_count.get(key):
            g.ellipse([x1 - 18, y0 - 14, x1 + 14, y0 + 18], fill="#c92a2a")
            g.text((x1 - 2, y0 + 2), str(open_count[key]), font=font(15, True), fill="white", anchor="mm")
    for x, label in [(300, "Интернет  |  сервер в РК (hoster.kz)"), (900, "сервер  |  почта вуза")]:
        for yy in range(int(20 * k), int(700 * k), 18):
            g.line([x * k, yy, x * k, yy + 9], fill="#e03131", width=3)
        g.text((x * k + 8, 8), label, font=font(15, True), fill="#e03131")

    circles = [pos[key] for key, typ, *_ in NODES if typ == "tm.Process"]

    def center(b):
        return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)

    def edge_point(b, toward):
        cx, cy = center(b)
        dx, dy = toward[0] - cx, toward[1] - cy
        hw, hh = (b[2] - b[0]) / 2, (b[3] - b[1]) / 2
        if b in circles:  # процесс рисуется кругом: точка на окружности, а не на углу квадрата
            s = 1 / math.hypot(dx / hw, dy / hh)
        else:
            s = min(hw / abs(dx) if dx else 1e9, hh / abs(dy) if dy else 1e9)
        return cx + dx * s, cy + dy * s

    for i, (key, src, dst, label, *_rest) in enumerate(FLOWS):
        a, b = edge_point(pos[src], center(pos[dst])), edge_point(pos[dst], center(pos[src]))
        red = open_count.get(key, 0) > 0
        col = "#c92a2a" if red else "#868e96"
        g.line([a, b], fill=col, width=3)
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        for da in (2.6, -2.6):
            g.line([b, (b[0] + 16 * math.cos(ang + da), b[1] + 16 * math.sin(ang + da))], fill=col, width=3)
        t = 0.42 if i % 2 else 0.58
        mx, my = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        bbox = g.textbbox((mx, my), label, font=font(13), anchor="mm")
        g.rectangle([bbox[0] - 4, bbox[1] - 2, bbox[2] + 4, bbox[3] + 2], fill="white")
        g.text((mx, my), label, font=font(13), fill="#343a40", anchor="mm")
    g.text((20, img.height - 34), "Красным — элементы и потоки с открытыми угрозами; число — сколько открытых угроз",
           font=font(15), fill="#495057")
    img.save(path)


def validate(model: dict, schema_path: Path) -> None:
    import jsonschema

    def nullable(node):  # схема Threat Dragon пишет nullable: true в стиле OpenAPI
        if isinstance(node, dict):
            if node.pop("nullable", False) and isinstance(node.get("type"), str):
                node["type"] = [node["type"], "null"]
            for v in node.values():
                nullable(v)
        elif isinstance(node, list):
            for v in node:
                nullable(v)
        return node

    jsonschema.validate(model, nullable(json.loads(schema_path.read_text(encoding="utf-8"))))
    print(f"схема Threat Dragon v2: OK ({schema_path.name})")


if __name__ == "__main__":
    model = build_model()
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
    draw_png(OUT_PNG)
    if len(sys.argv) > 1:
        validate(model, Path(sys.argv[1]))
    print(f"saved {OUT_JSON}\nsaved {OUT_PNG}; угроз: {len(THREATS)}")
