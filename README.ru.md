# outdated-skills

Пакет `outdated-skills` предназначен для уведомления в харнесе об устаревших зависимостях [APM](https://github.com/microsoft/apm) (`apm.yml`).

English version: [README.md](README.md)

![Уведомление на старте сессии](docs/screenshot.png)

## Установка

Выберите один режим и используйте его и для пакета, и для его хуков: пакет в проекте получает проектные хуки, глобальный пакет — глобальные.

### В проект (для репозитория или команды)

1. Установите пакет:

   ```bash
   apm install xronos-i-am/outdated-skills
   # Для репозиториев скиллов и пакетов, распространяемых как зависимости:
   apm install --dev xronos-i-am/outdated-skills
   ```

2. Запустите скилл `setup-outdated-skills` — он поставит проектные хуки для выбранных харнесов (Claude Code, Gemini CLI, Codex CLI, GitHub Copilot, Antigravity CLI, `opencode`, Cursor).

### Глобально (для всех проектов на машине)

1. Установите пакет глобально:

   ```bash
   apm install -g xronos-i-am/outdated-skills
   ```

2. Запустите скилл `setup-outdated-skills` — он поставит глобальные хуки для выбранных харнесов.

## Как работает?

- **На старте сессии** хук асинхронно запускает `apm outdated` и передаёт агенту строки `outdated`, ничего не меняя.
- **Для проверки и обновления** используйте скилл `outdated-skills` — он покажет устаревшие зависимости и обновит выбранные `ref` в `apm.yml` через `apm install`.

## Приватные репозитории и GitLab

Если зависимость в `apm.yml` находится в приватном репозитории (в том числе GitLab), `apm outdated` без авторизации не сможет проверить её новую версию и покажет статус `unknown` — хук пропустит такую зависимость.

Чтобы проверка работала, настройте доступ в самом `apm`:

- **По SSH** (если вход в GitLab настроен по SSH-ключу): `apm config set prefer-ssh true` — см. [apm config](https://microsoft.github.io/apm/reference/cli/config/).
- **По HTTPS** (токен или credential helper, включая self-managed GitLab): см. [Authentication](https://microsoft.github.io/apm/getting-started/authentication/) и [apm auth](https://microsoft.github.io/apm/reference/cli/auth/).

## Лицензия

[MIT](LICENSE)
