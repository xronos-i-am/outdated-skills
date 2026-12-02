# outdated-skills

Хук старта сессии: сообщает агенту об отставших зависимостях `apm.yml` проекта

## Установка

Глобально пакет не ставится: хук подключается зависимостью в `apm.yml` проекта, который он проверяет:

```yaml
dependencies:
  apm:
    - git: xronos-i-am/outdated-skills
```

## Что сообщает хук

Хук `SessionStart` запускает в каталоге сессии `COLUMNS=250 apm outdated` и передаёт агенту в контекст строки со статусом `outdated`: зависимости `apm.yml`, у которых вышла версия новее записанной.

- Хук только сообщает: `apm.yml`, `apm.lock.yaml` и установку он не меняет, `apm install` не запускает.
- Без `apm.yml` хук молчит.
- Без `apm.lock.yaml` сообщает, что проверка не сделана: `apm outdated` сверяет версии с lock-файлом.
- Если `apm outdated` завершился с ошибкой или в PATH нет `apm`, хук сообщает, что проверка не сделана.

### Доступ к gitlab

Установка идёт по транспорту из `apm.yml`: `git@…` и `ssh://…` — по SSH, достаточно настроенного SSH-ключа; `https://…` — по HTTPS, нужны учётные данные.

Проверка `apm outdated`, которую запускает хук, устроена иначе: версии gitlab-зависимостей она запрашивает по HTTPS, даже когда в `apm.yml` записан `git@…`, потому что lock-файл транспорт не хранит. Без входа по HTTPS такая зависимость показана как `unknown`, а не как отставшая; хук передаёт агенту только строки `outdated`, поэтому неизвестную зависимость он не покажет.

Если вход в gitlab настроен только по SSH, скажите об этом apm:

```bash
apm config set prefer-ssh true
```

Хук читает ту же конфигурацию, и версии зависимостей без явной схемы `apm outdated` запросит по SSH; явные `https://…` останутся на HTTPS. На одну сессию хватит `export APM_GIT_PROTOCOL=ssh`.

Для входа по HTTPS `apm` берёт учётные данные по очереди: `GITLAB_APM_PAT`, затем `GITLAB_TOKEN`, затем git credential helper. Self-managed gitlab, кроме `gitlab.com`, нужно объявить в `GITLAB_HOST` или `APM_GITLAB_HOSTS`: иначе хост считается обычным и gitlab-токены к нему не применяются. `type: gitlab` в `apm.yml` задаёт только маршрутизацию API, но хост не объявляет.

Токен в окружении, без правки git config:

```bash
export GITLAB_APM_PAT=<токен со scope read_repository>
```

Токен можно получить и выставить в окружение через `apm auth`:

```bash
eval "$(apm auth <хост> --export)"
```

Либо оставить вход через уже настроенный `glab`:

```bash
glab auth login --hostname <хост>
git config --global credential.https://<хост>.helper '!glab auth git-credential'
```

## Лицензия

[MIT](LICENSE)
