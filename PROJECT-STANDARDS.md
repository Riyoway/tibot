# tibot Project Standards

## Operating contract

- **Purpose:** Notify Discord subscribers about Tibo's reset-related public posts.
- **Profile:** Product. Python 3.11+ on Windows, Linux, and macOS; optional Docker deployment.
- **Scope:** Preserve the existing CLI, slash commands, subscriptions, embeds, individual channel mentions, and five supported locales. Keep English as the default and the first release at `1.0.0`.
- **Repository:** Public GitHub repository [Riyoway/tibot](https://github.com/Riyoway/tibot), with `main` as the default branch. Keep changes scoped to the requested work and follow the maintainer's instructions for commits and pushes.
- **Permissions:** This file describes the project and does not grant action permissions. Use the maintainer's instructions in the current session, including any continuing authorization for Git operations. Deployment, live Discord messages, and license selection require their own authorization.
- **Standards:** Riyoway Development Standards v0.6, commit `892e8c81cf6c12c37234ccc9f007e5bb007d0665`. The private `.ai/standards/` cache is excluded from Git and distribution archives.

## Code and dependencies

- Keep the `tibot` package and `python -m tibot` entry point. Use small modules with explicit responsibilities rather than a framework or plugin layer.
- Discord connection lifecycle, command handling, polling/delivery, persistence, and external API adapters have separate responsibilities. Keep SQL in the persistence layer.
- Use four spaces, double-quoted Python strings, and a 100-character formatter target. Ruff handles formatting, import ordering, and focused lint rules through `pyproject.toml`.
- Annotate public boundaries and structured state records. Use Python's built-in typing facilities; no additional runtime dependency is needed for types.
- Runtime dependencies stay in `requirements.txt`; development checks belong in `requirements-dev.txt`. Install them in a project virtual environment.
- Keep secrets out of logs, exception text, source archives, and commits. Preserve explicit input validation and Discord mention allowlists.

## Compatibility and behavior

- Keep `data/tracker.sqlite3`, the existing table/JSON formats, pending deliveries, and restart behavior compatible. Previously cached translations without a language field mean Japanese.
- Keep synchronous SQLite work on the event-loop thread. Move only blocking network operations to worker threads.
- Recheck subscriptions and language preferences after awaited translation. Scope translation reuse to the post, provider, and target language, preserving both Chinese scripts.
- English notifications use the original post. Translation failures preserve delivery of the original; providers never change automatically.
- Server alerts contain registered individual mentions in spoiler-formatted content (`||<@user_id> ...||`) above the embeds in one retained message. DM alerts contain no mentions. The existing mention registry and 50-user limit remain compatible; `/tibot test ping_me:true` mentions only the registered invoker.
- Command paths, option values, permission checks, ephemeral responses, DM opt-in, and user-only mentions are compatibility requirements.
- UI text belongs in UTF-8 locale catalogs. Preserve original links, neutral reset wording, native Discord timestamps, and UTF-16 message budgets. Source cleanup does not redesign the notification UI.

## Verification and delivery

Run these commands in the environment where development dependencies are installed:

```bash
python -m ruff check .
python -m ruff format --check .
python -m unittest discover -s tests -q
python -m tibot preview
python -m tibot preview --language ja
python -m tibot preview --language ko
python -m tibot preview --language zh-CN
python -m tibot preview --language zh-TW
```

The previews and automated tests do not send Discord messages. Runtime changes need relevant failure and restart tests. Keep the serialized command schema compatible and verify requested notification payload changes.

Before handing over a ZIP, check its integrity, version, locale files, and exclusion of `.env`, database files, caches, virtual environments, and private standards snapshots. Keep the README and contributor documentation in English. Live Discord, Windows/macOS, and Docker checks must be reported separately from offline tests when actually performed.
