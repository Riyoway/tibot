<p align="center">
  <img src="assets/tibot.webp" alt="tibot" width="200" />
</p>

# tibot

**v1.0.0** · Discord notifications for reset-related posts from [@thsottiaux](https://x.com/thsottiaux).

tibot watches a public announcement feed, identifies usage-reset reports and related posts, and sends Discord embeds to subscribed channels and DMs. English is the default language; Japanese, Korean, Simplified Chinese, and Traditional Chinese are available through slash commands. The default setup needs no X API key or translation API key.

The free [Codex Reset feed](https://codex-reset.com/) is curated. It includes selected announcements, **not every post or reply on X**. Notifications describe what a public post reports; they do not verify an individual account's quota.

[Japanese setup guide](SETUP.ja.md) · [Contributing and translations](CONTRIBUTING.md)

## Features

- English, Japanese, Korean, Simplified Chinese, and Traditional Chinese interface messages, notification labels, and command descriptions. Each channel and user can choose a language independently.
- Original post text, source link, post timestamp, and detection timestamp in Discord embeds. Discord renders absolute and relative times in each viewer's local format.
- Global and Banked reset labels with separate announcement, rollout, completion, and banked-availability states, derived from the original post.
- Optional post translation into the selected non-English language through the free MyMemory service. Translation errors fall back to the original text. English destinations use the original text without calling a translation service.
- Native embeds for alerts, command replies, status and help. Open the original post or translate it privately with the buttons below each alert.
- Slash commands for channel subscriptions, personal DMs, individual mentions, and language settings.
- Individual mentions in server channels, wrapped in Discord spoiler formatting (`||…||`) above the embeds in the same message. The message stays in the channel. DMs receive embeds only.
- A shared polling loop, SQLite settings, a persistent delivery queue, duplicate prevention, and retries.
- No privileged Discord intents. Python and Docker deployment options.

## Quick start

Requires Python 3.11 or later, a Discord bot token, and an internet connection. Keep the host running while you want notifications. The default services do not require a paid API subscription; hosting costs depend on where you run the bot.

### 1. Create and install a bot

Create a dedicated application named **tibot** in the [Discord Developer Portal](https://discord.com/developers/applications), then obtain its bot token. Install it in your server with the `bot` and `applications.commands` scopes.

The destination text channel must allow the bot to **View Channel**, **Send Messages**, and **Embed Links**. Members need permission to use application commands. Message Content and Server Members privileged intents are not required.

Use a dedicated application: tibot synchronizes its own global command tree at startup.

### 2. Configure the bot

Copy `.env.example` to `.env`, then set the token locally:

```dotenv
DISCORD_BOT_TOKEN=your_bot_token
```

Keep `.env` private. The bot obtains its application ID after login and reads channel and user IDs from Discord interactions. Use slash commands to register notification destinations; no IDs are required in `.env`.

### 3. Install and run

Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tibot run
```

Linux or macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m tibot run
```

With Docker, configure `.env` first, then run:

```bash
docker compose up -d --build
```

The Compose configuration stores application data in a named volume.

### 4. Subscribe in Discord

In a server text channel, run:

```text
/tibot channel on
/tibot mention add
/tibot test ping_me:true
```

Enabling a channel and sending a channel test require channel/server management permission. Members can subscribe or unsubscribe themselves from mentions. Use `/tibot dm on` for a personal DM subscription.

Commands are synchronized globally at startup; allow time for Discord to display them. The first successful poll establishes a baseline without sending historical posts. `/tibot test` retrieves the latest available post from the configured source, sends just that post as a sample, and does not advance the live cursor or trigger a normal alert. The free feed is curated, so its latest post may not be Tibo's latest X post.

## Language settings

Supported languages:

| Language | Value | Display name |
| --- | --- | --- |
| English (default) | `en` | English |
| Japanese | `ja` | 日本語 |
| Korean | `ko` | 한국어 |
| Simplified Chinese | `zh-CN` | 简体中文 |
| Traditional Chinese | `zh-TW` | 繁體中文 |

Choose a language for your DMs and replies, or for a server channel:

| Setting | Command | Applies to |
| --- | --- | --- |
| Personal Japanese | `/tibot language value:ja scope:me` | Your private command responses and DM notifications. |
| Personal Korean | `/tibot language value:ko scope:me` | Your private command responses and DM notifications. |
| Personal English | `/tibot language value:en scope:me` | Your private command responses and DM notifications. |
| Channel Japanese | `/tibot language value:ja scope:channel` | Notifications in the current registered server text channel. |
| Channel Simplified Chinese | `/tibot language value:zh-CN scope:channel` | Notifications in the current registered server text channel. |
| Channel Traditional Chinese | `/tibot language value:zh-TW scope:channel` | Notifications in the current registered server text channel. |
| Channel English | `/tibot language value:en scope:channel` | Notifications in the current registered server text channel. |

`scope` defaults to `me`. Changing a channel's language requires channel/server management permission. Personal preferences can be saved before enabling DMs. Channel and personal language choices are independent, persist across restarts, and remain saved when a subscription is disabled and enabled again.

`DEFAULT_LANGUAGE=en` supplies the language for users and channels without an explicit preference. Set it to another supported value if you want a different installation-wide fallback. Saved choices take precedence.

Command descriptions in Discord's command picker follow the Discord client's language, with English as the default. Command names and option identifiers remain English so examples such as `/tibot channel on` work consistently. Command replies and notifications follow the saved settings described above.

### Interface language and post translation

Interface strings are translated locally from bundled catalogs; they need no translation API. English notifications show the original source text. Non-English notifications try to add a translation in the selected language when a provider is enabled, while keeping the original text and link. Simplified and Traditional Chinese are separate targets. Cached translations are reused only for the same post, provider, and target language.

MyMemory is an optional anonymous service with usage and request-size limits. Posts that are too long or unsuitable for a request, quota errors, and service failures fall back to the original. The bot does not automatically switch to a paid provider.

Set `TRANSLATION_PROVIDER=none` to disable post translation entirely. This does **not** disable localized menus, replies, or embed labels. Optional DeepL and local Ollama adapters also support the selected target language; see the optional configuration below.

## Slash commands

| Command | Description |
| --- | --- |
| `/tibot channel on` | Enable alerts in the current server text channel. Requires management permission. |
| `/tibot channel off` | Stop channel alerts, cancel pending deliveries, and clear its mention list. Requires management permission. |
| `/tibot mention add [user]` | Subscribe yourself to channel mentions. Management permission is required to select another member. |
| `/tibot mention remove [user]` | Unsubscribe yourself from channel mentions. Management permission is required to select another member. |
| `/tibot mention list` | Show the current channel's configured users privately. |
| `/tibot dm on` | Subscribe yourself to DM alerts after receiving a confirmation DM. |
| `/tibot dm off` | Unsubscribe yourself from DM alerts. |
| `/tibot language value:<language> [scope:<me\|channel>]` | Set your personal language or the current channel's language. |
| `/tibot status` | Show source health, language settings, channel settings, and your DM status. |
| `/tibot help` | Show the command guide in your preferred language. |
| `/tibot test [dm] [ping_me]` | Fetch the latest available post and send it as a clearly labeled sample. `dm:true` targets your own DMs; `ping_me:true` mentions only you, if you are registered for channel mentions. |

The **View on X** button opens the source post. **Translate** opens a private language picker; it uses the original stored post and does not modify the shared message. The English option shows the original. Translation uses the configured provider, and failures retain the original text. New notification buttons remain usable after restarts when the data directory is retained.

Configuration replies are visible only to the person running the command. A DM subscription is global per user and can coexist with channel subscriptions. Channel mentions support up to 50 individual users. Only registered users appear in the spoiler text; roles, `@everyone`, and `@here` are excluded.

## Reset types and progress

Notifications show a reset type based on the original English post:

| Label | Meaning |
| --- | --- |
| **Global reset** | An automatic reset of the eligible usage allowances. |
| **Banked reset** | A reset saved to an account for later use. Receiving it does not itself refresh usage. |
| **Global + Banked reset** | The post describes both an automatic reset and a separate banked reset. |
| **Not specified** | Neither the original evidence nor the completion default below resolves the type. |

The classifier runs locally using rules developed from reviewed announcement examples, with no API key, model download, or inference service. It connects an action to the resource it changes: replenishing current usage allowances is a Global action; adding a stored reset for later use is a Banked grant; redeeming a saved reset is a Banked use. The words `global` and `banked` are not required. It also checks tense, negation, uncertainty, and propagation qualifiers.

Classification uses the original text, so translation does not change its category. Feed editorial labels, `scope`, and nearby timestamps are not classification evidence. The default `reset` monitor also accepts supported usage-replenishment statements without that literal word. Explicit password, database, device, and conversation resets are excluded from this default monitor. Questions and uncertain reset-related posts retain neutral notifications; other configured keywords keep literal substring matching.

Each reset action retains its own type and state:

| State | Meaning in the post |
| --- | --- |
| **Announced** | A future reset or grant is promised. |
| **In progress** | The reset or grant is being applied or is still propagating. |
| **Completed** | A direct or unspecified reset is reported complete. |
| **Available to use** | A banked grant is reported delivered for later redemption. |

A Global completion and a Banked promise in the same post appear as separate **Reset updates**. Historical banked balances do not establish a new grant. Questions, hints, and uncertain wording can remain unclassified while their original text is retained.

For `@thsottiaux`, a completed reset without a specified type, such as **the reset is done**, defaults to **Global · Automatic / Completed**. Explicit Banked wording and verified Banked reply/quote context take priority. Ambiguous mixed announcements and possible same-post Banked references block this default; a clearly separate future Banked grant keeps its own state. This is a notification policy for the monitored author, not a claim that the word *done* itself identifies a Global reset. It does not apply to other authors, unspecified future plans, or standalone **Done** without a reset referent.

Short updates can use explicit reply or quote links to observed posts by the same author. The bot follows at most two links, keeps up to 512 observations per source for 14 days, and shows a **Context** link when that evidence changes the classification. It never copies a parent's completion state. A parent mentioning both types cannot make a bare confirmation mean that both completed. The default `reset` keyword also permits unambiguous short reset updates; other configured keywords keep literal substring matching.

A short completion report can also use an observed direct explanation reply from the same author. The original must state completion itself, and the reply must identify the completed usage reset or delivered stored grant. Conflicting explanations remain unresolved. This can refine a pending notification without retranslating its body; already sent messages are not edited or replayed.

Context requires the source to supply the relationship and the parent to have been observed. The free feed may omit quoted-post IDs or entire posts, so some short confirmations remain unknown or are not delivered. Context is cached during the initial baseline without replaying historical notifications.

Completion reflects what the post reports; tibot does not verify an individual account's usage. “Global” refers to the accounts and allowances covered by the offer. See OpenAI's [How resets work in Codex](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex) for the official definitions.

The [historical-post research](docs/research/reset-history-2026-12-03.md) records the collection method, source-quality problems, per-post interpretations, regression coverage, and remaining limits.

## Configuration

Only `DISCORD_BOT_TOKEN` is required for the default setup. Add optional variables to `.env` only when overriding the built-in defaults. Environment variables override `.env`. Restart the bot after changing environment configuration; slash-command settings take effect without restarting.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DISCORD_BOT_TOKEN` | Required | Discord bot authentication. |
| `SOURCE` | `tracker` | Public curated feed. Optional `x` uses the official X API and requires credentials. |
| `X_USERNAME` | `thsottiaux` | Monitored author. The free feed supports this account only. |
| `DEFAULT_LANGUAGE` | `en` | Language for destinations and users without a saved choice; `en`, `ja`, `ko`, `zh-CN`, or `zh-TW`. |
| `TRANSLATION_PROVIDER` | `mymemory` | Post translation for non-English destinations: `mymemory`, `none`, `deepl`, or `ollama`. |
| `POLL_SECONDS` | `60` | Source polling interval; minimum 60 seconds. |
| `KEYWORDS` | `reset` | Comma-separated, case-insensitive substring matches; `reset` enables usage-reset interpretation, linked updates, and exclusion of explicitly unrelated resets. |
| `DATA_DIR` | `./data` | Persistent SQLite data directory. |

For optional provider overrides, set `SOURCE=x` with `X_BEARER_TOKEN` (the official X API may incur charges). The X user ID is looked up automatically unless `X_USER_ID` is explicitly supplied. For translation, set `TRANSLATION_PROVIDER=deepl` with `DEEPL_API_KEY` or `TRANSLATION_PROVIDER=ollama` with `OLLAMA_MODEL` (and `OLLAMA_URL` if not local). The DeepL API endpoint is inferred from the key unless `DEEPL_API_URL` is supplied.

Existing installations can still import legacy `DISCORD_CHANNEL_ID` and `MENTION_USER_IDS` settings once. Use slash commands for new subscriptions. Role IDs are not used for channel mentions.

## Verification and development

For development, install `requirements-dev.txt` in your virtual environment, then run the formatter check, lint, and tests:

```bash
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m ruff format --check .
python -m unittest discover -s tests -v
```

Use the same environment to inspect sample notifications and operating status:

```bash
python -m tibot preview
python -m tibot preview --language ja
python -m tibot preview --language ko
python -m tibot preview --language zh-CN
python -m tibot preview --language zh-TW
python -m tibot check
python -m tibot status
```

`preview` renders a sample embed payload offline without reading `.env`, using credentials, or sending a message. Its default language is English; `--language` is available only for `preview`.

`check` reads the configured source without sending messages or advancing the live cursor. `status` reads the local heartbeat and route status. The CLI `test-alert` command requires `DISCORD_CHANNEL_ID` and sends no mentions; `/tibot test` is the preferred Discord test.

Automated tests cover message rendering, settings persistence, feed processing, delivery retries, and localization. Live Discord command registration, DM delivery, and push notification behavior still require verification with a real bot and test server before deployment.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the project layout and translation workflow, and [PROJECT-STANDARDS.md](PROJECT-STANDARDS.md) for code conventions and compatibility requirements.

## Data and operating limits

- Keep `.env` and `data/tracker.sqlite3` across restarts and updates. The database stores subscriptions, language choices, user IDs, and delivery state. Do not commit these files. Run only one instance per data directory.
- Newly registered destinations receive posts created after registration. The initial source baseline does not replay earlier posts.
- The feed can publish after the original post, and its delay can exceed the polling interval. This bot cannot guarantee complete coverage or immediate alerts.
- Server alerts retain their spoiler-formatted mentions and embeds in one message. Discord notification settings determine whether recipients receive a sound or push notification.
- Permanent forbidden or missing-destination responses remove DM subscriptions. Users can subscribe again with `/tibot dm on`. Disabling a route cancels pending alerts, but an already in-flight message may still arrive.
- When enabled for a non-English destination, an external translation provider receives the public post text. Original-only English destinations do not make translation requests. Optional paid providers are used only when explicitly configured.

## License

No license has been selected yet. Before publishing tibot as an open-source project, the maintainer must choose a license and add its `LICENSE` file.
