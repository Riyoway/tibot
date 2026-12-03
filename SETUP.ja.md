# tibot v1.0.0｜セットアップ

tibot は Tibo（[@thsottiaux](https://x.com/thsottiaux)）の reset 関連投稿を Discord に通知する Bot です。**デフォルトは英語**で、スラッシュコマンドから日本語・韓国語・中国語（簡体字／繁体字）に切り替えられます。

無料設定では [Codex Reset](https://codex-reset.com/) の公開フィードを使います。このフィードに掲載された投稿が対象で、X の全投稿・返信を取得するものではありません。

## 1. Discord Bot を作る

[Discord Developer Portal](https://discord.com/developers/applications) で名前を `tibot` にして専用の Application を作り、Bot Token を取得してください。Token は自分の PC で設定し、チャットや GitHub に公開しないでください。

Guild Install で `bot` と `applications.commands` のスコープを選び、通知したいサーバーに追加します。対象のテキストチャンネルで必要な Bot 権限は次の 3 つです。

- チャンネルを見る（View Channel）
- メッセージを送信（Send Messages）
- 埋め込みリンク（Embed Links）

Message Content Intent や Server Members Intent は不要です。ユーザーにはアプリケーションコマンドの使用権限が必要です。

Bot は起動時に自分のグローバルコマンドを同期します。ほかの用途と兼用せず、専用の Application を使ってください。

## 2. 無料設定で起動する

Python 3.11 以上を用意します。Windows PowerShell で展開したフォルダを開き、以下を実行します。

```powershell
Copy-Item .env.example .env
notepad .env
```

`.env` の `DISCORD_BOT_TOKEN` に取得した Token を入力します。通常はチャンネル ID やメンション ID の入力は不要です。

```dotenv
DISCORD_BOT_TOKEN=ここに自分のBotトークン
```

X API キーや翻訳 API キーは不要です。以下で仮想環境を作成し、依存パッケージをインストールして起動します。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tibot run
```

Linux／macOS の場合は以下を使ってください。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m tibot run
```

Docker の場合は `.env` の設定後、`docker compose up -d --build` で起動できます。データは名前付きボリュームに保存されます。

コマンドが Discord に表示されない場合は登録ログ、インストールスコープ、サーバー内の権限を確認し、Discord 側に反映されるまで待ってください。

## 3. 言語を設定する

利用できる言語は次のとおりです。デフォルトは英語です。Discord の選択肢では言語名が表示されます。

| 言語 | 設定値 |
| --- | --- |
| 英語 | `en` |
| 日本語 | `ja` |
| 韓国語 | `ko` |
| 中国語（簡体字） | `zh-CN` |
| 中国語（繁体字） | `zh-TW` |

### 自分の返信と DM を日本語にする

```text
/tibot language value:ja scope:me
```

`scope` を省略しても `me` になります。この設定は自分だけに表示されるコマンド返信と、自分宛ての DM 通知に適用されます。DM 通知の登録前にも設定できます。

英語に戻す場合は `/tibot language value:en scope:me` を実行してください。
韓国語なら `/tibot language value:ko scope:me`、中国語なら `value:zh-CN` または `value:zh-TW` を選びます。チャンネルの言語も同じ値を `scope:channel` で設定できます。

### サーバーチャンネルの通知を日本語にする

通知したいチャンネルで、管理権限を持つ人が以下を実行します。

```text
/tibot channel on
/tibot language value:ja scope:channel
```

チャンネルの言語は個人の設定と独立しています。自分の DM は日本語、サーバーの通知は英語という使い方もできます。言語設定は再起動や通知の停止・再登録後も保持されます。

未設定のユーザーとチャンネルには `.env` の `DEFAULT_LANGUAGE` を使います。標準は `en` です。自分の Bot 全体の初期値を日本語にしたい場合だけ `DEFAULT_LANGUAGE=ja` に変更して再起動してください。保存済みの言語設定が優先されます。

Discord のコマンド候補の説明文は Discord クライアントの言語に合わせて表示されます。コマンド名や引数名は英語のままなので、`/tibot channel on` などの入力方法は変わりません。

## 4. 通知先とメンションを設定する

サーバーチャンネルの通知を有効にしたら、以下で自分をメンション対象に追加し、テストできます。

```text
/tibot mention add
/tibot test ping_me:true
```

`channel on` とチャンネルへの `test` にはチャンネル管理またはサーバー管理権限が必要です。自分のメンション登録・解除には管理権限は不要です。他のメンバーを設定する場合は管理権限が必要です。テストの Ping は登録済みの実行者本人だけが対象です。

| コマンド | 内容 |
| --- | --- |
| `/tibot channel on` | 現在のチャンネルを通知先に追加 |
| `/tibot channel off` | 通知を停止し、未送信通知とメンション設定を削除 |
| `/tibot mention add [user]` | メンション対象を追加。省略時は自分 |
| `/tibot mention remove [user]` | 対象を解除。省略時は自分 |
| `/tibot mention list` | 現在の対象者を確認 |
| `/tibot dm on` | 自分の DM 通知を有効にする |
| `/tibot dm off` | 自分の DM 通知を無効にする |
| `/tibot language value:<language> [scope:<me\|channel>]` | 自分または現在のチャンネルの言語を設定 |
| `/tibot status` | 監視状況、言語、現在のチャンネルと自分の DM 設定を確認 |
| `/tibot help` | 使用できるコマンドを表示 |
| `/tibot test [dm] [ping_me]` | 取得元の最新投稿1件をサンプルとして送信。`dm:true` で自分の DM、`ping_me:true` で登録済みの自分だけをメンションする |

DM 通知は `/tibot dm on` の実行者本人にのみ登録されます。Discord のプライバシー設定などで DM が拒否される場合は登録できません。チャンネルと DM の両方を受け取ることもできます。

`/tibot test` は取得元の最新投稿1件を使用します。無料フィードは全投稿を取得するものではありません。通常の通知履歴や監視カーソルは変更しません。

通知の「Xで見る」ボタンで原文を開けます。「翻訳」ボタンで言語を選ぶと、自分だけに翻訳が表示されます。翻訳できない場合は原文を表示します。

## 5. Embed・メンション・翻訳

サーバーチャンネルには、メンションと Embed を1つのメッセージで送信します。Embed の上に、登録済みユーザーへのメンションを Discord のスポイラー記法 `||…||` でまとめて表示します。このメッセージはチャンネルに残ります。

Embed には原文・X リンク・投稿日時・検知日時を表示します。日本語・韓国語・中国語設定で翻訳が利用できる場合は、選択した言語の訳も追加します。

メンション対象は1チャンネルにつき最大50人の個別ユーザーです。ロール・`@everyone`・`@here` は対象外です。通知設定コマンドの応答は実行者だけに見えます。DM はメンションを付けず、Embed のみを送信します。

日時は Discord の `<t:UNIX:F>`（絶対時刻）と `<t:UNIX:R>`（相対時刻）を使います。Embed の標準 timestamp は元投稿の日時です。表示時刻は各ユーザーの Discord クライアントに合わせて変わります。

### Global reset と Banked reset

英語の原文からリセットの種類を判定し、Embed に表示します。

| 表示 | 意味 |
| --- | --- |
| **Global reset** | 告知の対象となる利用枠に自動適用されるリセット |
| **Banked reset** | 後で使うために保存されるリセット権。付与だけでは利用枠は回復しません |
| **Global + Banked reset** | 自動リセットと、別途保存されるリセット権の両方についての告知 |
| **明記なし** | 原文・文脈と、下記の完了報告の既定ルールでも種類を決められない投稿 |

判定は、調査した告知の用例をもとにローカルのルールで行います。追加の API キー・モデルのダウンロード・推論サービスは不要です。「現在の利用枠を回復した」「保存して後で使うリセット権を追加した」「保存済みの権利を使った」を分けて読み、`global`・`banked` の単語がなくても種類を判定します。時制・否定・不確実な表現・反映待ちの条件も確認します。

翻訳文ではなく原文を使うため、表示言語によって判定は変わりません。近い時刻の別投稿やフィードの編集上の分類・`scope` から種類を推測しません。標準の `reset` 監視では、単語がなくても利用枠の回復を明確に報告した投稿を通知対象に含めます。パスワード・データベース・端末・会話のリセットだと明記された投稿は除外します。リセットに関する質問や曖昧な投稿は、完了と断定せず従来どおり通知対象になります。

リセットごとに種類と状態を判定し、「予告」「反映中」「完了」「配布済み・使用可能」を区別します。Global の完了と Banked の追加予定が同じ投稿にあれば、それぞれの状態を表示します。過去に受け取った Banked reset の説明を、新しい配布とは扱いません。

`@thsottiaux` の「the reset is done」のような、種類を明記しないリセット完了報告は **Global｜自動適用｜完了** を既定にします。Banked の明記や、確認できた Banked の告知への返信・引用があればそちらを優先します。両方を含む告知への曖昧な続報や、同じ投稿内の Banked を指す可能性がある場合は Global に補完しません。明確に別の将来の Banked 配布なら、完了したリセットとは分けて表示します。この補完は Tibo の通知用のルールであり、他の投稿者・種類が不明な予告・リセットの文脈がない「Done」単独には適用しません。

短い続報は、取得済みの本人の投稿への返信・引用 ID が確認できる場合に文脈を使います。最大2段のリンクをたどり、判定に利用した告知へのリンクを Embed に表示します。直近14日・最大512投稿を取得元ごとに保存し、親投稿の完了状態をそのまま引き継ぐことはありません。標準の `reset` キーワードでは、文脈が確認できた短い完了報告なども通知対象になります。その他のキーワードは従来どおり本文の部分一致です。

短い完了報告に対して、後から本人が直接返信して内容を説明した場合も文脈に使えます。元の投稿自身が完了を述べ、説明返信が完了した利用枠の回復または配布済みのリセット権を特定できる場合に限ります。説明が食い違う場合は種類を保留します。送信待ちの通知は翻訳を維持したまま判定を更新できますが、送信済みの通知を書き換えたり再送したりはしません。

無料フィードに引用 ID や親投稿が含まれない場合は文脈を特定できません。初回取得の投稿は文脈用に保存しますが、過去の通知は再送しません。収集した実例と分析の詳細は [履歴調査レポート（英語）](docs/research/reset-history-2026-12-03.md) を参照してください。

完了表示は投稿の報告内容を示し、個別アカウントの利用枠は確認していません。Global の対象アカウントや利用枠は告知ごとに異なります。公式の定義は [How resets work in Codex](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex) を参照してください。

### 英語の通知

元投稿の原文を表示します。英語の通知先については翻訳サービスを呼び出しません。

### 日本語・韓国語・中国語の通知

標準設定では無料の MyMemory による、英語から選択した言語への翻訳を試します。中国語は簡体字と繁体字を区別し、保存済みの翻訳も言語ごとに再利用します。利用上限、長文、複数段落、サービスエラーなどで翻訳できない場合も原文を通知します。自動で有料サービスに切り替えることはありません。

翻訳を使わない場合は `.env` で `TRANSLATION_PROVIDER=none` に変更して再起動します。各言語の案内文や Embed の項目名は、翻訳サービスを無効にしても使えます。

## 6. データと運用

- 設定と通知状態は `data/tracker.sqlite3` に保存されます。更新や再起動時は `.env` と `data/` を保持し、同じデータディレクトリを使う Bot を同時起動しないでください。
- `.env` に設定したチャンネル ID と個別ユーザー ID は、サーバーテキストチャンネルと確認できた場合だけ一度取り込みます。ロール ID は取り込みません。以降は Discord のコマンドから設定します。
- 初回の正常取得では過去投稿をまとめて通知しません。新規登録した通知先には登録後に投稿された内容だけを配信します。
- 無料フィードの掲載遅延もあるため、60 秒は確認間隔であり通知までの時間保証ではありません。
- Bot を動かす PC やサーバーは稼働し続ける必要があります。無料 API を使っても、実行環境によってはホスティング費用がかかります。
- メンション時の通知音やプッシュ通知は、受信者の Discord の通知設定に従います。
- チャンネル停止時は未送信の通知をキャンセルします。ただし、すでに送信中のメッセージは取り消せない場合があります。
- DM が恒久的な権限エラー・宛先消失エラーになった場合は登録を解除します。再度 `/tibot dm on` で登録してください。
- 英語以外への翻訳を有効にすると、外部翻訳サービスに公開投稿本文を送ります。Bot Token は翻訳サービスに送りません。

## 7. 確認コマンド

仮想環境の Python を使って実行してください。

```powershell
.\.venv\Scripts\python.exe -m tibot preview
.\.venv\Scripts\python.exe -m tibot preview --language ja
.\.venv\Scripts\python.exe -m tibot preview --language ko
.\.venv\Scripts\python.exe -m tibot preview --language zh-CN
.\.venv\Scripts\python.exe -m tibot preview --language zh-TW
.\.venv\Scripts\python.exe -m tibot status
.\.venv\Scripts\python.exe -m tibot check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

`preview` は `.env` や通信を使わず、送信せずにサンプル Embed の JSON を表示します。標準は英語で、`--language` に `ja`・`ko`・`zh-CN`・`zh-TW` を指定して各言語を確認できます。`--language` は `preview` 専用です。

`status` は稼働状態を確認し、`check` は通知せずにフィードを読み取ります。実際の Discord でのコマンド登録、DM 配信、プッシュ通知は Bot Token とテスト用サーバーで確認してください。自動テストだけでは実配信の確認はできません。

## 公開について

README とコントリビューション案内は英語です。OSS として公開する前にライセンスを選び、`LICENSE` ファイルを追加してください。現時点ではライセンスを設定していません。
