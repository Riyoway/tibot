# Contributing to tibot

Thank you for helping improve tibot. Keep changes focused, explain the resulting behavior, and include a way to verify it. Public issue reports and examples must omit bot tokens, private configuration, and personal Discord IDs.

The project has not selected a license yet. The maintainer should resolve the license before opening the project for public contributions.

## Local setup

Use Python 3.11 or later and create a virtual environment. The [README](README.md#quick-start) includes Windows, Linux, and macOS instructions. Install the development dependencies with that environment's Python:

```bash
python -m pip install -r requirements-dev.txt
```

Read [PROJECT-STANDARDS.md](PROJECT-STANDARDS.md) for the project's conventions and compatibility requirements. Python code uses four spaces, double quotes, and Ruff's 100-character formatting target. Ruff and its rules are pinned in `requirements-dev.txt` and `pyproject.toml`.

Check formatting, imports, and lint before running the tests:

```bash
python -m ruff check .
python -m ruff format --check .
```

Use `python -m ruff format .` to apply formatting. Review changes made by `python -m ruff check --fix .` before including them.

Run the tests and inspect the notification languages:

```bash
python -m unittest discover -s tests -v
python -m tibot preview --language en
python -m tibot preview --language ja
python -m tibot preview --language ko
python -m tibot preview --language zh-CN
python -m tibot preview --language zh-TW
```

These commands do not send Discord messages. Use your own dedicated bot and test server for changes involving command synchronization, Discord permissions, or delivery. A private test should cover channel embeds with spoiler-formatted mentions, self-only test mentions, DM opt-in/opt-out, and language persistence when those behaviors change.

## Project layout

| Path | Responsibility |
| --- | --- |
| `tibot/bot.py` | Discord connection lifecycle, command synchronization, and shutdown. |
| `tibot/commands.py` | Slash command registration, permission checks, and localized responses. |
| `tibot/__main__.py` | CLI argument handling and startup. |
| `tibot/samples.py` | Shared sample post and translation for CLI previews and Discord tests. |
| `tibot/i18n.py` | Language selection, catalog loading, and English fallback. |
| `tibot/locales/en/` | Default English message catalogs. |
| `tibot/locales/ja/` | Japanese message catalogs. |
| `tibot/locales/ko/` | Korean message catalogs. |
| `tibot/locales/zh-CN/` | Simplified Chinese message catalogs. |
| `tibot/locales/zh-TW/` | Traditional Chinese message catalogs. |
| `tibot/routes.py` | Persistent subscriptions, preferences, and mention settings. |
| `tibot/state.py` | SQLite source state, delivery queue, and process locking. |
| `tibot/models.py` | Post/translation values, cache compatibility, and typed state records. |
| `tibot/multidelivery.py` | Delivery to multiple destinations with registered channel mentions. |
| `tibot/app.py` | Synchronous single-channel delivery runner. |
| `tibot/delivery.py` | Safe, bounded Discord embed payloads and message API requests. |
| `tibot/reset_types.py` | Local classification of Global, Banked, combined, and unspecified reset posts. |
| `tibot/retry.py` | Shared retry timing for polling and delivery. |
| `tibot/http.py` | Bounded HTTP requests, redacted errors, and service cooldowns. |
| `tibot/sources.py` | Public feed and optional X API adapters. |
| `tibot/translation.py` | Optional translation of post text into the selected non-English language. |
| `tests/` | Offline unit and integration tests. |

## Updating translations

Interface strings live in UTF-8 JSON catalogs under `tibot/locales/<language>/`. Each catalog maps stable message keys to strings. Different files within one language must use unique keys.

1. Add or update the English string in `tibot/locales/en/`.
2. Add the matching string to every supported locale catalog: `ja`, `ko`, `zh-CN`, and `zh-TW`.
3. Preserve placeholder names such as `{user_id}` exactly. Placeholders can move within a translated sentence, but must not be renamed, added, or removed.
4. Reference the key through `text(key, locale, **values)` instead of embedding user-visible prose in Python code.
5. Run the tests and inspect the relevant preview payloads.

English is the runtime fallback for a missing translated string. Treat missing keys and mismatched placeholders as defects to fix before a release.

Command descriptions and choice labels use Discord's localization support. Keep command and option identifiers stable in English. Command descriptions, including translated descriptions, must fit Discord's 100-character limit. Preserve Markdown syntax and deliberate line breaks in messages. Keep notification wording neutral: a post can discuss a planned, conditional, or denied reset.

### Adding another language

Create catalogs under a new locale directory, register the language in the supported-language and display-name mappings in `tibot/i18n.py`, and add the appropriate entry to `DISCORD_LOCALES` for command localization. Preserve Chinese script and region distinctions in locale resolution. Include tests for locale resolution, English fallback, placeholders, persistent settings, and embed size limits. Update the README's language list and examples.

Interface localization and post translation are separate features. A new interface language does not automatically add a translation target to MyMemory, DeepL, or Ollama. Explicitly implement and test any additional post-translation target; otherwise display the original post with correctly localized labels. Cache keys must include the provider and target language so a translation is never reused for the wrong destination language. Existing saved translations without target metadata are treated as Japanese for compatibility.

## Changes to delivery behavior

Preserve individual-user opt-in, permission checks, explicit mention allowlists, original source links, and duplicate prevention. Tests should exercise observable behavior, especially retries, restarts, subscription removal, and independent destinations.

Use fixtures or mocks for automated tests. Do not require live tokens or send messages to real users from the test suite. Keep SQLite operations on the event-loop thread and move only blocking network work into worker threads. Recheck subscriptions, language settings, and registered mention recipients after awaited translation. Server alerts carry spoiler-formatted mentions and embeds in one retained message; DM alerts have no mentions. Preserve self-only mention behavior for `/tibot test ping_me:true`.

Do not commit or package `.env`, the database, logs, caches, virtual environments, or the private `.ai/standards/` snapshot. A source ZIP includes the locale catalogs and development configuration; it does not include installed dependencies.

For a proposed change, describe the problem, the new behavior, and the checks performed. Keep the main README in English; update the Japanese setup guide when installation or command usage changes.
