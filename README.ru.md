# outdated-skills

Пакет `outdated-skills` предназначен для уведомления в харнесе об устаревших зависимостях [APM](https://github.com/microsoft/apm) (`apm.yml`).

English version: [README.md](README.md)

![Уведомление на старте сессии](docs/screenshot.png)

## Установка

Выберите один режим и используйте его и для пакета, и для его хуков: пакет в проекте получает проектные хуки, глобальный пакет — глобальные.

### В проект (для репозитория или команды)

1. Установите пакет как dev-зависимость:

   ```bash
   apm install --dev 'xronos-i-am/outdated-skills#^2.0.0'
   ```

2. Запустите скилл `setup-outdated-skills` — он поставит проектные хуки для выбранных харнесов (Claude Code, Gemini CLI, Codex CLI, GitHub Copilot, Antigravity CLI, `opencode`, Cursor).

### Глобально (для всех проектов на машине)

1. Установите пакет глобально:

   ```bash
   apm install -g 'xronos-i-am/outdated-skills#^2.0.0'
   ```

2. Запустите скилл `setup-outdated-skills` — он поставит глобальные хуки для выбранных харнесов.

## Как работает?

- **На старте сессии** хук асинхронно запускает `apm outdated` и сообщает об устаревших зависимостях (помечая транзитивные родителем), ничего не меняя.
- **Для проверки и обновления** используйте скилл `outdated-skills` — он разбирает устаревшие зависимости через APM CLI, обновляет плавающие ссылки через `apm update` и выбранные прямые пины через `apm install`.

## По сравнению с Dependabot

Dependabot в GitHub тоже умеет обновлять `apm.yml` (с ноября 2026), но работает иначе:

| | Dependabot (APM) | outdated-skills |
| --- | --- | --- |
| Где работает | только GitHub | любой харнесс или терминал с APM |
| Когда | по расписанию, пул-реквестами | на старте сессии, без PR |
| GitLab и self-managed | не поддерживает | поддерживает, когда `apm` может прочитать репозиторий |
| Транзитивные зависимости | только прямые | помечает транзитивную родителем |
| Обновление | пул-реквест на каждую зависимость | скилл `outdated-skills` запускает `apm update` / `apm install` |

Инструменты дополняют друг друга: Dependabot — пул-реквест в CI, хук — напоминание в сессии.

## Приватные репозитории и GitLab

Если зависимость в `apm.yml` находится в приватном репозитории (в том числе GitLab), `apm outdated` без авторизации не сможет проверить её новую версию и покажет статус `unknown` — хук пропустит такую зависимость.

Чтобы проверка работала, настройте доступ в самом `apm`:

- **По SSH** (если вход в GitLab настроен по SSH-ключу): `apm config set prefer-ssh true` — см. [apm config](https://microsoft.github.io/apm/reference/cli/config/).
- **По HTTPS** (токен или credential helper, включая self-managed GitLab): см. [Authentication](https://microsoft.github.io/apm/getting-started/authentication/) и [apm auth](https://microsoft.github.io/apm/reference/cli/auth/).

## Лицензия

[MIT](LICENSE)
