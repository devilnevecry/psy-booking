# Развёртывание

Инструкция для обычного Linux-хостинга с PHP и Python (подходит и VPS, и shared-хостинг
с SSH). Пример путей — `/var/www/psychologist_site`; замените на свой каталог.

## 1. Требования

- PHP 8.0+ с `pdo_sqlite`, `mbstring`, `json`;
- Python 3.11+, `python3-venv`, `pip`;
- SQLite 3;
- Apache с `mod_headers`, `mod_expires` (или nginx);
- HTTPS-сертификат (Let's Encrypt);
- исходящий доступ к `api.telegram.org` для бота.

## 2. Схема каталогов

```
/var/www/psychologist_site/
├── site/          ← DocumentRoot, доступен из браузера
├── app/           ← вне веб-корня: bootstrap.php, .env, data/
└── tg_psy/        ← вне веб-корня: бот, .venv, bookings.db
```

Критично: `app/` и `tg_psy/` **не должны** быть доступны по HTTP. Если хостинг позволяет
держать только один каталог, alternatives: положить приватные каталоги рядом с
`public_html` (как в примере выше) либо запретить к ним доступ на уровне веб-сервера.

`site/api/_boot.php` ищет `bootstrap.php` в `APP_DIR`, затем в `../../app`,
`../../../app`, `../../../../app` относительно `site/api/`. При нестандартной раскладке
задайте переменную окружения `APP_DIR` в конфигурации веб-сервера.

## 3. Установка

```bash
sudo mkdir -p /var/www/psychologist_site
sudo chown -R "$USER":www-data /var/www/psychologist_site
git clone https://github.com/devilnevecry/psychologist_site.git /var/www/psychologist_site
cd /var/www/psychologist_site
```

### Конфигурация

```bash
cp app/.env.example app/.env
cp tg_psy/.env.example tg_psy/.env
chmod 600 app/.env tg_psy/.env
```

Заполните:

- `ADMIN_ID` — Telegram ID психолога (в обоих файлах, можно несколько через запятую);
- `BOT_TOKEN` — токен из @BotFather (`tg_psy/.env`);
- `DB_PATH` — один и тот же абсолютный путь: `/var/www/psychologist_site/tg_psy/bookings.db`;
- `IP_HASH_SECRET` — `openssl rand -hex 32`.

### Бот

```bash
cd /var/www/psychologist_site/tg_psy
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt   # включает RapidOCR для проверки скриншотов оплаты
.venv/bin/python -m bot.main   # первый запуск: создаст bookings.db и схему
```

Проверьте, что база появилась и бот отвечает на `/start`. Остановите процесс (`Ctrl+C`)
перед настройкой службы.

### Права

```bash
sudo chown -R www-data:www-data /var/www/psychologist_site/tg_psy
sudo chmod 750 /var/www/psychologist_site/tg_psy
sudo chmod 640 /var/www/psychologist_site/tg_psy/bookings.db
```

Пользователь веб-сервера (`www-data`/`apache`/`nginx`) должен иметь запись в каталог с
базой — SQLite создаёт рядом файлы `-wal` и `-shm`, а также нужно право на запись в
`app/data/` для логов:

```bash
sudo chown -R www-data:www-data /var/www/psychologist_site/app/data
```

## 4. Веб-сервер

### Apache

```apache
<VirtualHost *:443>
    ServerName juliaturbasova.ru
    ServerAlias www.juliaturbasova.ru
    DocumentRoot /var/www/psychologist_site/site

    <Directory /var/www/psychologist_site/site>
        AllowOverride All
        Require all granted
    </Directory>

    # приватные каталоги на всякий случай закрыты и на уровне vhost
    <DirectoryMatch "/var/www/psychologist_site/(app|tg_psy)">
        Require all denied
    </DirectoryMatch>

    SSLEngine on
    SSLCertificateFile      /etc/letsencrypt/live/juliaturbasova.ru/fullchain.pem
    SSLCertificateKeyFile   /etc/letsencrypt/live/juliaturbasova.ru/privkey.pem

    ErrorLog  ${APACHE_LOG_DIR}/psychologist_error.log
    CustomLog ${APACHE_LOG_DIR}/psychologist_access.log combined
</VirtualHost>
```

`site/.htaccess` уже задаёт заголовки безопасности, кеширование статики, запрет
индексации каталогов и доступа к `.env`, `*.db`, `*.log`, `*.py`, `*.sh`.

### nginx + php-fpm

```nginx
server {
    listen 443 ssl http2;
    server_name juliaturbasova.ru www.juliaturbasova.ru;
    root /var/www/psychologist_site/site;
    index index.html;

    ssl_certificate     /etc/letsencrypt/live/juliaturbasova.ru/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/juliaturbasova.ru/privkey.pem;

    # те же правила, что в .htaccess
    location ~ /\. { deny all; }
    location ~* \.(sqlite|db|env|log|sql|py|sh|md|bak)$ { deny all; }

    location ~ \.php$ {
        include snippets/fastcgi-php.conf;
        fastcgi_pass unix:/run/php/php8.2-fpm.sock;
        add_header Cache-Control "no-store" always;
    }

    location / {
        try_files $uri $uri/ =404;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "strict-origin-when-cross-origin" always;
        add_header X-Frame-Options "SAMEORIGIN" always;
    }

    location ~* \.(webp|jpg|jpeg|png|svg|css|js)$ {
        expires 7d;
        add_header Cache-Control "public";
    }
}
```

## 5. Автозапуск бота

### systemd (рекомендуется)

Отредактируйте `tg_psy/deploy/julia-bot.service`: укажите `User` и `WorkingDirectory`,
затем:

```bash
sudo cp tg_psy/deploy/julia-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now julia-bot
sudo systemctl status julia-bot
journalctl -u julia-bot -f
```

`WorkingDirectory` обязателен: `python-dotenv` ищет `.env` в текущем каталоге.

### cron + watchdog (без systemd)

```bash
chmod +x /var/www/psychologist_site/tg_psy/deploy/watchdog.sh
```

```cron
* * * * * /var/www/psychologist_site/tg_psy/deploy/watchdog.sh
```

Скрипт запускает бота, если тот не работает, и перезапускает, если «пульс»
(`meta.hb_work`) старше 180 секунд. Логи: `tg_psy/bot.stdout`, `tg_psy/watchdog.log`.

## 6. Проверка после установки

```bash
curl -s https://juliaturbasova.ru/api/health.php | python3 -m json.tool
curl -s "https://juliaturbasova.ru/api/health.php?strict=1" -o /dev/null -w '%{http_code}\n'
curl -s https://juliaturbasova.ru/api/availability.php | head -c 300
```

Ожидаемо: `db: true`, `bot.ok: true`, `outbox.pending: 0`, код `200` в strict-режиме.

Мониторинг uptime можно повесить на `?strict=1`: он отвечает `503`, если бот не
обновлял пульс более 120 секунд или Telegram недоступен дольше 5 минут.

## 7. Резервные копии

SQLite в режиме WAL нельзя копировать обычным `cp` на работающей базе. Используйте
онлайн-бэкап:

```bash
sqlite3 /var/www/psychologist_site/tg_psy/bookings.db \
  ".backup '/var/backups/psy/bookings-$(date +%F).db'"
```

Cron-пример (ежедневно в 3:00, хранение 14 дней):

```cron
0 3 * * * sqlite3 /var/www/psychologist_site/tg_psy/bookings.db ".backup '/var/backups/psy/bookings-$(date +\%F).db'" && find /var/backups/psy -name 'bookings-*.db' -mtime +14 -delete
```

Копируйте также `app/.env` и `tg_psy/.env` в защищённое место.

### Автобэкап и ротация логов (`tg_psy/deploy/backup_db.py`)

`backup_db.py` ежедневно делает онлайн-бэкап БД через sqlite backup API в
`<корень аккаунта>/psy-backups/bookings-YYYY-MM-DD.db`, проверяет целостность
(`PRAGMA integrity_check`), удаляет бэкапы старше 14 дней и ротирует
`tg_psy/bot.stdout` (copy-truncate — watchdog держит файл открытым) и
`tg_psy/cron.log` при размере больше 20 МБ, оставляя копии `.1/.2/.3`.
Скрипт печатает только короткие итоги, при ошибке завершается с кодом 1.

```cron
30 3 * * * cd ~/www/tg_psy && .venv/bin/python deploy/backup_db.py >> ~/psy-backups/backup.log 2>&1
```

## 8. Обновление

```bash
cd /var/www/psychologist_site
sudo -u www-data git pull --ff-only
sudo -u www-data tg_psy/.venv/bin/pip install -r tg_psy/requirements.txt
sudo systemctl restart julia-bot
```

Схема мигрирует автоматически при старте бота (только добавление колонок и индексов).
После обновления проверьте `/api/health.php`. Если менялись формулировки согласия —
поднимите `CONSENT_VERSION` в `app/bootstrap.php`, `tg_psy/bot/config.py` и в документах
`site/docs/`.

Откат: `git checkout <previous-tag-or-commit>` и повторный рестарт.

## 9. Диагностика

| Симптом | Причина и решение |
| --- | --- |
| API отвечает `{"error":"misconfigured"}` | `bootstrap.php` не найден: проверьте раскладку каталогов или задайте `APP_DIR` |
| `availability_error PDOException` в `app/data/app.log` | нет прав на каталог с `bookings.db` или неверный `DB_PATH` |
| `503 unavailable` при записи | база заблокирована/недоступна; смотрите лог и права |
| `nohup: ... Permission denied` в `bot.stdout` | `.venv` создан другим пользователем; пересоздайте venv под нужным пользователем |
| Бот молчит, `bot.ok=false` | процесс не запущен либо упал: `systemctl status` / `watchdog.log` |
| `TelegramConflictError` / 409 | запущено два экземпляра: остановите лишний, `bot.lock` держит только один |
| Записи с сайта есть, уведомлений нет | `outbox.pending > 0`: проверьте доступ бота к Telegram и `last_error` |
| На сайте нет слотов | не заданы рабочие окна в `/admin` либо `min_lead_minutes` съедает сегодняшние часы |

Логи: `journalctl -u julia-bot`, `tg_psy/bot.stdout`, `tg_psy/watchdog.log`,
`app/data/app.log` (без персональных данных).

## 10. Чек-лист безопасности

- [ ] `app/.env` и `tg_psy/.env` имеют права `600`, лежат вне веб-корня;
- [ ] `bookings.db`, `*.db-wal`, `*.db-shm` недоступны по HTTP;
- [ ] включён HTTPS и редирект с HTTP;
- [ ] `IP_HASH_SECRET` заменён на случайный;
- [ ] `ADMIN_ID` содержит только реальные ID психологов;
- [ ] настроены бэкапы базы и проверено восстановление;
- [ ] `?strict=1` добавлен в мониторинг;
- [ ] после смены токена бота обновлён `BOT_TOKEN` и выполнен рестарт.
