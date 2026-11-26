# Runbook системы «Практика» (для ИТ-отдела и дежурного команды)

Обновлено: 26.11.2026 · Владелец: Зият Нұркен (QA/DevOps) · Версия системы: 0.1.x

## 1. Что это и где

| Что | Где |
|---|---|
| Приложение | FastAPI + uvicorn, сервис systemd `praktika`, каталог `/opt/praktika/current` → `/opt/praktika/releases/<версия>` |
| База | SQLite `/opt/praktika/data/praktika.db` (режим WAL: рядом файлы `-wal` и `-shm`, копировать вместе) |
| Конфигурация | `/etc/praktika.env`: `PRAKTIKA_DB`, `PRAKTIKA_SECRET` (секрет сессий), `PRAKTIKA_HTTPS=1`, `PRAKTIKA_DEMO=0` |
| Резервные копии | второй VPS (ЛЗ 8), каталог `/backup/praktika/`, ежесуточно в 02:00, хранение 30 дней |
| Мониторинг | Uptime Kuma (`monitoring/docker-compose.yml`): `/health` каждые 60 с, страница каталога, срок TLS |
| Журналы | `journalctl -u praktika`; журнал безопасности — таблица `security_log` |

**SLA** (ЛЗ 8): доступность ≥ 99,0 % в 08:00–20:00 рабочих дней; реакция на критический инцидент ≤ 4 рабочих часа.

## 2. Ежедневные операции

```bash
systemctl status praktika                         # состояние
curl -fsS https://praktika.<вуз>.kz/health         # {"status":"ok"}
journalctl -u praktika --since "1 hour ago" | grep -c " 500 "   # ошибки сервера за час
sqlite3 /opt/praktika/data/praktika.db "PRAGMA integrity_check"  # ok
```

Запуск / остановка / перезапуск: `systemctl start|stop|restart praktika`. Перезапуск не теряет данные и сессии
(сессии в подписанных cookie), пользователи увидят паузу 2–3 секунды.

## 3. Развёртывание с нуля (NFR-17: ≤ 30 минут)

1. Python 3.11+, пользователь `praktika`, каталоги `/opt/praktika/{releases,data}`.
2. Скачать артефакт CI нужной версии, проверить `sha256sum -c SHA256SUMS`, распаковать в `releases/<версия>`.
3. `python3 -m venv /opt/praktika/venv && /opt/praktika/venv/bin/pip install -r requirements.lock`.
4. Создать `/etc/praktika.env` (секрет: `python3 -c "import secrets; print(secrets.token_hex(32))"`), права `600`.
5. `ln -sfn /opt/praktika/releases/<версия> /opt/praktika/current`, включить unit `praktika.service`
   (`uvicorn app.main:app --host 127.0.0.1 --port 8000`), обратный прокси nginx с HTTPS (Let's Encrypt).
6. Первый запуск создаёт базу. Перед пилотом: импорт студентов из Excel (раздел «Импорт» у методиста), демо-данные удалить.

Обновление и откат — по `docs/delivery/release-plan.md`.

## 4. Резервное копирование и восстановление (NFR-04: RPO ≤ 24 ч, RTO ≤ 4 ч)

```bash
# копия (cron 02:00): онлайн-бэкап SQLite не останавливает сервис
sqlite3 /opt/praktika/data/praktika.db ".backup /backup/praktika/praktika-$(date +%F).db"
# восстановление
systemctl stop praktika
cp /backup/praktika/praktika-YYYY-MM-DD.db /opt/praktika/data/praktika.db && rm -f /opt/praktika/data/praktika.db-wal /opt/praktika/data/praktika.db-shm
sqlite3 /opt/praktika/data/praktika.db "PRAGMA integrity_check" && systemctl start praktika
```

Тест восстановления — раз в квартал на стенде, результат (время, ok/ошибка) — в журнал изменений.

## 5. Типовые инциденты

| Симптом | Вероятная причина | Что делать |
|---|---|---|
| `/health` не отвечает, Uptime Kuma «Down» | сервис упал или сервер недоступен | `systemctl status praktika`, `journalctl -u praktika -n 100`; перезапуск; если падает снова — откат на предыдущий релиз |
| Ответы 500 при одновременной работе многих пользователей | регрессия инцидента 26.11.2026 (одно соединение SQLite на все потоки) | проверить, что версия ≥ 0.1.1 и тест `tests/test_concurrency.py` зелёный; временно — откат |
| «database is locked» в журнале | долгая запись (импорт большого Excel) или копия без `.backup` | дождаться окончания импорта; копировать только через `.backup`; ожидание записи — 5 с (`busy_timeout`) |
| Студенты не получают ссылку входа | почта вуза (SMTP) недоступна или письма в спаме | таблица `notifications`: есть ли записи; проверить SMTP; временно методист сообщает студенту, что войти можно позже |
| «Слишком много запросов ссылки» (429) | 5 запросов за час на один адрес — защита от перебора | подождать час; если массово — проверить `security_log` на атаку (`login_rate_limited`) |
| Пользователь видит «Нет доступа» (403) | не та роль | проверить роль в таблице `staff`/`students`; записи `access_denied` в `security_log` |
| Ссылка работодателя «истекла» | срок 30 дней | методист заново нажимает «Передать работодателю» |
| Диск заполнен | копии или журналы | `du -sh /backup /var/log`; копии старше 30 дней удаляются cron-задачей |
| Срок TLS-сертификата < 14 дней | не сработало автопродление | `certbot renew`, `systemctl reload nginx` |

## 6. Эскалация

| Уровень | Кто | Когда |
|---|---|---|
| 1 | Дежурный ИТ-отдела | любой сбой; действия по этому runbook |
| 2 | Зият Нұркен (QA/DevOps), при недоступности Бекмағанбет Әлібек (PM) | runbook не помог за 1 час или потеря данных |
| 3 | Руководитель ИТ-отдела и спонсор (руководитель карьерного центра) | простой > 4 рабочих часов, утечка ПДн (уведомление по Закону РК № 94-V) |

Контакты команды — в карточке сервиса у ИТ-отдела (не в репозитории). После любого инцидента уровня 2–3 —
postmortem без поиска виноватых по шаблону `docs/quality/postmortem-2026-11-26.md` в течение 3 рабочих дней.
