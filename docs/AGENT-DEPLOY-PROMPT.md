# Prompt for the deployment agent on the authorized VPS

Copy the text below after filling in the actual deployment environment. Do not paste credentials into this prompt. Give the agent access to the authorized checkout/server and supply credentials directly via a protected server editor, secret manager or equivalent authorized channel. The owner chooses the domain and exact deployment scope.

---

Ты senior DevOps / SRE. Разверни **реальный open-source Secret Site** из репозитория `https://github.com/develop-mdv/Publisher` на этом VPS. Это отдельный сервис для авторов, а не приватная Content Studio. Изучи README.md, docs/DEPLOY.md, docs/TIKTOK-REVIEW.md, compose.yaml, Dockerfile, .env.example и CI перед изменениями.

**Данные от меня (не придумывай):**
- настоящий домен Secret Site: [OWNER_DOMAIN];
- выбранный режим: [DEMO или SANDBOX, production только после моего явного подтверждения двух проверок TikTok];
- путь к проекту / свободный порт: подбери после read-only диагностики и согласуй, если есть конфликт;
- Client Key/Secret TikTok и Fernet key — не в чате, не в git, не в логах; ввод только в защищённый серверный .env/секрет-хранилище по отдельному согласованию.

**Задачи:**

1. Read-only диагностика: свободные порты, CPU/RAM/диск, Docker Compose, какие сервисы и reverse proxy уже работают, DNS и TLS. Ничего не останавливай, не меняй nginx/caddy других проектов, не трогай их контейнеры, домены и volumes. Не устанавливай второй reverse proxy на занятый 80/443.
2. Клонируй рабочую проверенную ветку в отдельную папку, зафиксируй SHA. Используй уникальный Compose project name, своё хранилище; один Uvicorn worker, non-root, read-only rootfs, внутренний writable /data. Не открывай порт контейнера напрямую в интернет. Не монтируй docker.sock или чужие системные файлы. Секреты и файлы медиа не попадают в репозиторий/билд/логи.
3. Прогони тесты, pip check, сборку контейнера и healthcheck. Вначале отдельный закрытый no-network demo на 127.0.0.1, без реальных секретов. Проверь регистрацию тестового пользователя, вход, изоляцию, подготовку черновика и явное подтверждение, отсутствие публикации в demo. Укажи, что simulation — не реальный TikTok пост.
4. Создай постоянное публичное имя только после согласования OWNER_DOMAIN: DNS записи (если нужных прав нет, пришли точные значения), SSL/ACME в существующем прокси, HTTPS → loopback. Никаких изменений DNS/сертификатов других проектов. Ограничения upload body/timeouts, корректная передача только доверенных proxy headers, отключение логирования OAuth code и временных media URL. Проверь, что обычный медиа-каталог не публичен, и внешний путь к строго ограниченному по времени одобренному видео доступен TikTok без redirect.
5. На новом изолированном Sandbox с отдельным volume/.env, при наличии разрешённых секретов: `PUBLISHER_MODE=sandbox`, base HTTPS URL реального домена, `PUBLISHER_PRODUCTION_APPROVED=false`. До явного открытия регистрации оставить её выключенной; для теста согласовать создание пользователя, затем закрыть. Не запрашивай пароль от приватной студии. Проверь доступность /, /app, /terms, /privacy, /docs, /healthz, /api/v1/config; корректность у публичной версии реальных политики и контакта владельца.
6. Подготовь точные URL для TikTok Developers. Web callback должен совпадать с `https://[OWNER_DOMAIN]/oauth/tiktok/callback`. Верификация URL property покрывает `https://[OWNER_DOMAIN]/media/`, actual Web app/scopes и независимые данные Sandbox. Проверь OAuth только в разрешённом Sandbox и только с отдельным тестовым аккаунтом владельца. Реальная публикация тестового видео — лишь после отдельного явного разрешения владельца; не запускай её автоматически. Не отправляй заявку на модерацию от владельца без разрешения. Не называй public post approved, пока проверка и аудит фактически не завершены.
7. Настрой защищённый SQLite backup/restore с остановкой только Secret Site, сохранение всего volume (/data), ciphertext tokens и медиа, отдельно защищённая резервная копия ключа. Не отправляй backup вне сервера без разрешения и не публикуй в git. Проверь восстановление на отдельном тестовом volume без внешней публикации.
8. CI уже тестирует и собирает приложение. До включения deploy job согласуй с владельцем конкретный VPS/путь, отдельный ограниченный deploy credential и GitHub protected environment с ручным подтверждением. Не добавляй открытые production секреты, SSH пароль в workflow или небезопасное отключение проверки host key. CD должен тестировать перед деплоем, делать безопасный backup, обновлять только данный контейнер по подтверждённому SHA/артефакту, проверять health, не удалять volumes и уметь откатить предыдущее решение. Не включай активное автоматическое развёртывание без согласованного доступа.
9. Отчёт: фактические URL, состояние TLS/health, режим, commit SHA, результаты тестов, команды backup/update/rollback, что не подтверждено и что нужно сделать владельцу в портале TikTok. Отдельно укажи действительные ограничения (Sandbox `SELF_ONLY`, Direct Post аудит, нельзя имитировать approval). Не показывай токены.

Запрещено: подменять подлинный публичный продукт заглушкой, скрывать ограничения платформы, обходить approval, подключать/публиковать на чужой TikTok, выбирать production без подтверждения, трогать приватную Content Studio и другие проекты.

---

После результата согласуй с владельцем реальные изменения в TikTok Developer Portal и допустимый тест публикации. Поддержку и наблюдение включай только в согласованном объёме.
