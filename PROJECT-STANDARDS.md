# tibot Project Standards

## Operating contract

- **Purpose:** Notify Discord subscribers about Tibo's reset-related public posts.
- **Profile:** Product. Python 3.11+ on Windows, Linux, and macOS; optional Docker deployment.
- **Scope:** Preserve the existing CLI, slash commands, subscriptions, embeds, Ghost Ping, and five supported locales. Keep English as the default and the first release at `1.0.0`.
- **Current delivery:** A source ZIP. This working copy has no Git repository or remote. Issue, branch, and PR operations are not required for this local package; establish them when a repository is connected.
- **Permissions:** Local implementation, verification, and updating the requested ZIP are in scope. No remote push, publication, deployment, real Discord messages, or license selection is authorized by this file.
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
- Preserve the different policies for normal delivery retries, uncertain temporary mentions, and known-message deletion retries. Never repeat an uncertain Ghost Ping.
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

The previews and automated tests do not send Discord messages. Runtime changes need relevant failure and restart tests. Command/rendering refactors must preserve the serialized command schema and notification payloads.

Before handing over a ZIP, check its integrity, version, locale files, and exclusion of `.env`, database files, caches, virtual environments, and private standards snapshots. Keep the README and contributor documentation in English. Live Discord, Windows/macOS, and Docker checks must be reported separately from offline tests when actually performed.
