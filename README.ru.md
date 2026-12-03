# outdated-skills

Хук старта сессии и скиллы для аудита изменений, диагностики доступа к GitLab/APM и безопасного обновления зависимостей `apm.yml` проекта.

## Скиллы пакета

| Скилл | Что делает |
| --- | --- |
| `outdated-skills` | проверяет отставшие зависимости, аудитит изменения между версиями, диагностирует доступ к GitLab/APM и обновляет `ref` с автоматическим откатом |
| `setup-outdated-skills` | ставит и проверяет уведомления на старте сессии для Antigravity CLI (`agy`), `opencode`, Cursor и OpenAI Codex CLI |

## Установка в проект

Глобально пакет не ставится — он подключается как проектная зависимость в `apm.yml`:

```bash
apm install xronos-i-am/outdated-skills
```

В репозиториях самих скиллов и пакетов, которые распространяются как зависимости, ставьте его в `devDependencies`, чтобы он не утекал транзитивно в чужие проекты и глобальный `~/.apm/`:

```bash
apm install --dev xronos-i-am/outdated-skills
```

## Уведомления на старте сессии

- **Claude Code, Gemini CLI, Codex CLI и GitHub Copilot** получают `SessionStart`-хук автоматически из `.apm/hooks/` при `apm install` (если указаны в `targets`).
- **Antigravity CLI (`agy`), `opencode`, Cursor** (а также **Codex CLI** при пользовательской установке или без APM) настраиваются скиллом `setup-outdated-skills` — он запускает `scripts/install-hooks.sh` и проверяет установку через `--verify`.
- **Проектный режим (`--project`)** — кладёт адаптеры в `.agents/hooks.json`, `.opencode/plugins/outdated-skills.ts`, `.cursor/hooks.json` и `.codex/hooks.json`; так как `apm install` перезаписывает `.opencode/`, плагин стоит коммитить или переустанавливать в `setup`-таргете проекта.
- **Глобальный режим (`--global`)** — ставит хуки на всю машину в `~/.gemini/config/hooks.json`, `~/.config/opencode/plugins/outdated-skills.ts`, `~/.cursor/hooks.json` и `~/.codex/hooks.json`.

### Что сообщает хук

Хук `SessionStart` запускает в каталоге сессии `COLUMNS=250 apm outdated` и передаёт агенту в контекст строки со статусом `outdated`: зависимости `apm.yml`, у которых вышла версия новее записанной.

- Хук только сообщает: `apm.yml`, `apm.lock.yaml` и установку он не меняет, `apm install` не запускает.
- Без `apm.yml` хук молчит.
- Без `apm.lock.yaml` сообщает, что проверка не сделана: `apm outdated` сверяет версии с lock-файлом.
- Если `apm outdated` завершился с ошибкой или в PATH нет `apm`, хук сообщает, что проверка не сделана.

### Доступ к GitLab

Установка идёт по транспорту из `apm.yml`: `git@…` и `ssh://…` — по SSH, достаточно настроенного SSH-ключа; `https://…` — по HTTPS, нужны учётные данные.

Проверка `apm outdated`, которую запускает хук, устроена иначе: версии GitLab-зависимостей она запрашивает по HTTPS, даже когда в `apm.yml` записан `git@…`, потому что lock-файл транспорт не хранит. Без входа по HTTPS такая зависимость показана как `unknown`, а не как отставшая; хук передаёт агенту только строки `outdated`, поэтому неизвестную зависимость он не покажет.

Если вход в GitLab настроен только по SSH, скажите об этом `apm`:

```bash
apm config set prefer-ssh true
```

Хук читает ту же конфигурацию, и версии зависимостей без явной схемы `apm outdated` запросит по SSH; явные `https://…` останутся на HTTPS. На одну сессию хватит `export APM_GIT_PROTOCOL=ssh`.

Для входа по HTTPS `apm` берёт учётные данные по очереди: `GITLAB_APM_PAT`, затем `GITLAB_TOKEN`, затем git credential helper. Self-managed GitLab, кроме `gitlab.com`, нужно объявить в `GITLAB_HOST` или `APM_GITLAB_HOSTS`: иначе хост считается обычным и GitLab-токены к нему не применяются. `type: gitlab` в `apm.yml` задаёт только маршрутизацию API, но хост не объявляет.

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
