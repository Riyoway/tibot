"""Compare local source captures with reviewed, hash-bound historical annotations.

This command performs no network requests. The public manifest contains metadata
and paraphrases; supply your own source captures to evaluate full original text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tibot.reset_types import analyze_reset_post  # noqa: E402


def evaluate(manifest: dict, captures: dict) -> dict:
    posts = {post["id"]: post for post in captures["posts"]}
    results = []
    skipped = []
    for annotation in manifest["records"]:
        post_id = annotation["id"]
        if not annotation["gold_eligible_without_further_review"]:
            skipped.append({"id": post_id, "reason": "provisional_annotation"})
            continue
        captured = posts.get(post_id, {})
        candidates = [
            captured.get(field, "") for field in ("text", "primary_text", "primary_rendered_text")
        ]
        text = next(
            (
                value
                for value in candidates
                if isinstance(value, str)
                and value
                and hashlib.sha256(value.encode("utf-8")).hexdigest()
                == annotation["annotated_text_sha256"]
            ),
            None,
        )
        if text is None:
            skipped.append({"id": post_id, "reason": "missing_or_changed_source_text"})
            continue
        expected = {
            (signal["reset_type"], signal["phase"])
            for signal in annotation["text_only_event_signals"]
            if signal["phase"] != "unknown"
        }
        actual = {
            (signal.reset_type, signal.phase)
            for signal in analyze_reset_post(text).signals
            if signal.phase != "unknown"
        }
        results.append(
            {
                "id": post_id,
                "url": annotation["url"],
                "expected": sorted(expected),
                "actual": sorted(actual),
                "exact_match": actual == expected,
                "missed": sorted(expected - actual),
                "unexpected": sorted(actual - expected),
            }
        )
    return {
        "classifier_sha256": hashlib.sha256(
            (Path(__file__).resolve().parents[1] / "tibot/reset_types.py").read_bytes()
        ).hexdigest(),
        "classifier_files_sha256": {
            name: hashlib.sha256(
                (Path(__file__).resolve().parents[1] / name).read_bytes()
            ).hexdigest()
            for name in ("tibot/reset_types.py", "tibot/reset_mechanisms.py")
        },
        "scope": "Known type/phase pairs in complete primary own text; no linked-context inference.",
        "interpretation": "Regression comparison, not production precision/recall. Review disagreements and annotation uncertainty.",
        "annotated_posts": len(manifest["records"]),
        "evaluated_posts": len(results),
        "exact_event_sets": sum(row["exact_match"] for row in results),
        "posts_with_missed_pairs": sum(bool(row["missed"]) for row in results),
        "posts_with_unexpected_pairs": sum(bool(row["unexpected"]) for row in results),
        "skipped": skipped,
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "captures", type=Path, help="JSON object containing a posts array with id/text"
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "docs/research/reset-history-2026-12-03.json",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = evaluate(
        json.loads(args.manifest.read_text(encoding="utf-8")),
        json.loads(args.captures.read_text(encoding="utf-8")),
    )
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
