# Reset history and classification

Research date: December 3, 2026. This study examines what Tibo's public posts report, rather than whether a reset reached a particular account. Dates in the source index and the table below use UTC.

## Collection and evidence

The study reviewed **135 distinct posts by `@thsottiaux`**, dated September 17, 2025 through December 3, 2026. Original post IDs and authors were checked against both X's public oEmbed and syndication responses. **112 posts returned ordinary bodies; 23 returned long-form previews.** A verified preview does not authenticate text that appears only in a longer third-party mirror.

Discovery used [Codex Reset](https://codex-reset.com/), [resets.today](https://resets.today/en/), and [codexresets.net](https://codexresets.net/). Their public feeds and archives produced 645 distinct candidate IDs, including ordinary conversation and context. **645 is not a count of reset announcements.** The selected 135 include genuine announcements, follow-ups, questions, requests, historical references, and difficult negative examples.

The primary responses establish **79 explicit relationships: 57 quotes and 22 replies**. Of those, **57 point to posts by the same author**. Editorial calendar groupings and nearby timestamps do not establish an X reply or quote relationship.

The [per-post research index](reset-history-2026-12-03.json) contains all 135 source URLs, timestamps, text hashes, evidence quality, analyst interpretations, and verified relationship IDs. It contains independently written summaries rather than full copies of posts. The [regression fixture](../../tests/fixtures/reset_history.json) contains 22 short primary excerpts and two verified quote relationships. Excerpt labels describe the excerpt being tested, not an unseen remainder of a long post.

X documents its public embedding interface in the [oEmbed API reference](https://docs.x.com/x-for-websites/oembed-api). Syndication responses were used as additional research evidence for the known public IDs; they are not a new runtime dependency or a promise of a supported timeline API.

## Interpret the action, audience, and state separately

An automatic usage reset and a banked grant are different actions. A banked grant can be distributed to everyone while still requiring later redemption. An automatic reset can cover only selected plans. OpenAI's [reset definitions](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex) explicitly distinguish these mechanisms and account eligibility.

The text-only classifier uses **Global** for direct or automatic replenishment of the eligible usage allowance. The word does not mean every account is covered. **Banked** means a stored reset that can be redeemed later. An unspecified reset remains unspecified in these evidence annotations. The runtime notification policy described below can supply a Global default.

The phases describe statements in the post:

| Phase | Evidence required |
| --- | --- |
| Announced | A firm future action, rather than a wish or conditional possibility. |
| In progress | An action or propagation is explicitly underway, with delivery still pending. |
| Completed | A direct or unspecified reset is explicitly reported complete. |
| Available to use | A banked grant is explicitly reported added, delivered, or usable. |
| Unknown | The available text does not establish a phase. |

Each action retains its own phase. A post reporting an earlier completion and a new promise is not one uniformly completed event. Describing how a previously granted banked reset works does not announce another automatic reset.

## Historical cases that changed the design

| Post | Interpretation and consequence |
| --- | --- |
| [March 3](https://x.com/thsottiaux/status/2028649088594436225) | The incident was fixed, but the reset was still promised. Incident completion must not become reset completion. |
| [March 10](https://x.com/thsottiaux/status/2031216405266481489) | A future rate-limit reset uses a common spelling variant. Recognize the local action without requiring one exact spelling. |
| [March 11](https://x.com/thsottiaux/status/2031605592352313567) | The reset button was pressed, with visibility still expected later. Triggering an action is not proof of full propagation. |
| [June 18](https://x.com/thsottiaux/status/2067399435009622521) | A direct reset and a separate stored reset are both described. This is a genuine combined offer. The wording leaves room for conservative phase interpretation. |
| [June 28](https://x.com/thsottiaux/status/2071381664853319742) | A hard reset was applied. Existing banked balances are background, so this must not become a new combined grant. The decisive clause is present in the official preview. |
| [June 29](https://x.com/thsottiaux/status/2071740419030053227) | Two future benefits have separate delivery windows: direct replenishment and an additional banked grant. The primary preview includes both promises. |
| [July 13](https://x.com/thsottiaux/status/2076735790567338203) | A banked grant was added. Its explanation of future redemption is not another completed automatic reset. |
| [September 9](https://x.com/thsottiaux/status/2097752790177370535) | Replacement grants concern affected banked-reset users. One mirror omitted the opening sentence identifying the mechanism; missing context is not always at the end of a post. |
| [October 8](https://x.com/thsottiaux/status/2108040921044639779) | A short arrival confirmation quotes a banked-loading announcement. An explicit relation supports the subtype; broad audience wording alone does not. |
| [October 11](https://x.com/thsottiaux/status/2109132167112782291) | A propagation confirmation quotes an explicit Global plan. The child's own completion wording and the parent's type can be combined. |
| [November 1](https://x.com/thsottiaux/status/2116942192497533418) | A request for a banked reset is not a grant, even when the author is Tibo. |
| [November 11](https://x.com/thsottiaux/status/2120410480204525936) | A tentative banked-reset hint does not establish a firm announcement or completed delivery. |
| [December 2](https://x.com/thsottiaux/status/2127987172976529572) | The previous propagation completed and another reset was promised. The official quote links the earlier action to the December 1 Global announcement. |
| [December 3](https://x.com/thsottiaux/status/2128395632465576043) | Completion is explicit. The post has no verified quote or reply target, and its own body does not specify Global or Banked. The evidence annotation remains unspecified; the runtime notification policy displays Global / Completed. |

## Source problems found during collection

- Some calendars mark an event completed even when the linked original post is a future promise. A retrospective event outcome is not a label for the wording at publication time.
- Some captured pages include sign-in interface text, metrics, or a truncated preview. These are not complete original bodies.
- At least one archive combined Tibo's short statement with another person's quoted question. Quote text must keep its own author and cannot be treated as Tibo's assertion.
- Observation and event timestamps can differ from the original creation time. Notifications use the original post timestamp for **Posted** and a separate local detection timestamp.
- An archive's synthetic occurrence suffix can represent two planned days from one post. Canonical numeric post IDs are deduplicated before counting.
- Feed fields such as `scope`, an editorial event kind, or a reset marker are discovery aids, not classification evidence.

## Runtime boundaries

Classification is a pure local operation on original text. There is no LLM call, model download, additional API key, or paid inference service. Translation cannot alter the labels.

The mechanism rules bind an action to its object. A replenished current usage allowance supports Global; a stored voucher, pass, or reset that the user can redeem later supports Banked. Granting that entitlement and spending it are separate events. A promise about the allowance restored **when a banked reset is redeemed** is an explanation of that mechanism, not an additional automatic reset announcement. The rules also cover noun phrases describing a refill, account and plan modifiers, completion adjectives, and bounded references to earlier sentences. They remain an explicit English grammar, with conservative abstention for unsupported wording.

The default `reset` monitor accepts supported usage-replenishment reports even when the literal word is absent. It excludes resets explicitly scoped to unrelated objects, including passwords, databases, devices, editor settings, and conversations. Scope is checked per clause so an unrelated reset in one sentence does not hide a separate usage reset. Questions and uncertain reset posts can still produce neutral notifications. Other configured keywords retain literal substring matching.

The notification layer applies an author-specific default after text and linked-context analysis: a supported but untyped completion from `@thsottiaux` is displayed as **Global / Completed**. Explicit Banked evidence takes priority, and ambiguous Banked or mixed context blocks the default. A separate future Banked grant retains its own state. Bare completion words without a reset referent and other authors do not receive this default. The rule is recorded as `tibo_completion_default`; it does not change the independent historical annotations or the text-only evaluator's results.

For linked updates, the source must provide an explicit reply or quote ID. Only previously observed posts from the same author and source are eligible. The cache is bounded to 512 observations per source and 14 days, and traversal stops after two edges. It is stored transactionally with ingestion and survives restarts. Historical observations seed context without replaying old notifications.

A parent can establish a reset referent or subtype; it cannot supply the child's completion state. Ambiguous references, other authors, missing parents, cycles, and expired context are rejected. A parent containing both kinds of reset supplies an ambiguity guard for a bare confirmation. A completed banked redemption also supplies that guard, so its follow-up cannot be mistaken for a newly available grant. An author's fallback Global classification is not promoted into independently verified Global evidence for a child.

A short completion can also use a direct explanation reply that has been observed from the same author and source. The original supplies completion; the explanation must independently identify a completed automatic reset or an available stored grant. A future promise, an explicitly separate event, or an unrelated reply cannot explain the earlier completion. Conflicting explanations preserve ambiguity. This reverse lookup applies only to the post being classified and cannot extend an ancestor's two-edge traversal budget.

An explanatory reply can refine an already pending report even when a cursor-based feed returns only the new reply. A verified, observed original revision can connect an explanation to the latest queued edit. Sent messages and historical baseline rows are not replayed. If a newer edit changes a queued post into an explicitly unrelated reset, the obsolete pending body is withdrawn. Deduplication remains per canonical post, so two distinct posts about one event can each produce a notification.

The free feed currently provides reply IDs but may omit quote IDs and entire posts. Runtime context therefore covers only the relationships actually available to the bot. The research's fuller historical evidence does not make the free feed exhaustive. No heuristic joins posts merely because they happened close together.

## Evaluation

The annotations were written independently of classifier outputs. Of the 135 records, **99 have sufficiently complete primary text and sufficiently clear manual labels for the strict comparison**. Long-form previews and uncertain interpretations remain in the index with exclusion reasons. They are useful research evidence but do not inflate the strict comparison.

The corpus was selected from reset archives and difficult examples; it is not a random sample of the full timeline or an unseen benchmark. Results describe regression agreement with the reviewed annotations, not production precision, recall, or a guarantee about future posts. A conservative abstention is reported separately from an unsupported assertion. Manual interpretations can also be revised when better evidence becomes available.

The [original recorded comparison](reset-evaluation-2026-12-03.json) matched the known type/phase pairs on **96 of 99** eligible posts. Three posts contained missed pairs and none contained additional unsupported pairs under these annotations: an adjectival description of already-reset usage, a replacement described through backward reference, and the December 2 completion when evaluated without its quote metadata. This snapshot is preserved rather than replaced by a later score.

### Mechanism and context revision

The [updated historical comparison](reset-evaluation-2026-12-03-mechanisms.json) matches **98 of 99** eligible posts, with **one missed pair and no additional unsupported pairs** under the unchanged annotations. It now covers the adjective and replacement cases. The remaining December 2 completion needs its quote context; the text-only comparison deliberately does not inject that information. Its explicitly linked interpretation is tested separately.

Two sets of synthetic scenarios were authored independently of the implementation under test. They check notification eligibility and aggregate type as well as the exact affirmative event pairs. Their frozen labels were reviewed after failures and were not changed to fit the classifier.

| Evaluation | First check | After disclosure and fixes |
| --- | --- | --- |
| Main meaning scenarios | Existing release: 19/40; first mechanism candidate: 21/40 | 40/40 |
| Five additional contrasts, authored before inspecting revised outputs | 2/5 | 5/5 |

The initial failures are material: nominal usage refills and saved entitlements were missed, and an unrelated database reset and historical redemptions could become current events. The first additional audit exposed more stored-entitlement wording and an elapsed-time history gap. Code review also found that a saved reset's effect expressed with a finite pronoun clause could create a spurious Global action. These observations led to bounded grammar and scope corrections, not whole-post or post-ID overrides.

The final **45/45** is regression coverage after the cases were disclosed. It is not an unseen accuracy result and does not establish reliable interpretation of arbitrary future wording. The [evaluation record](reset-semantic-evaluation-2026-12-03.json) preserves first-pass outputs, final outputs, fixture hashes, and implementation hashes. Both [main scenarios](../../tests/fixtures/reset_semantic_challenge.json) and [additional contrasts](../../tests/fixtures/reset_semantic_contrasts.json) are synthetic, reproducible offline, and separate from the primary historical annotations.

Representative final decisions:

| Synthetic post | Result |
| --- | --- |
| Everyone's Codex allowance is back to 100%. | Global / Completed |
| We added one reset that you can save and use later. | Banked / Available to use |
| The refill of Codex usage balances is underway; several account groups are still waiting for their turn. | Global / In progress |
| We have restored all eligible Codex allowances to their starting amount. Next Tuesday, a separate reset voucher will be issued that you may keep until you need it. | Global / Completed and Banked / Announced |
| The password reset is done. | Excluded by the default reset monitor |
| The reset is done. | Global / Completed through the documented Tibo default, unless stronger Banked or ambiguous context applies |

Run the selected historical excerpts together with the synthetic and persistence regressions:

```bash
python -m unittest discover -s tests -q
```

To compare complete original captures with the public annotations, supply a local JSON object with a `posts` array. Each record needs `id` and `text`; research captures with `primary_text` or `primary_rendered_text` are also accepted. The evaluator checks the annotation's SHA-256 before using a body and makes no network requests:

```bash
python scripts/evaluate_reset_history.py path/to/captures.json --output evaluation.json
```

Unknown phases are excluded from affirmative event pairs. The output lists exact event-set agreement, missed pairs, unexpected pairs, skipped evidence, and per-post disagreements. Keep source captures private unless their redistribution is permitted; the public index supplies source links and summaries.
