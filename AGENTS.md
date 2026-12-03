# Project instructions for AI coding agents

This project follows the **private** canonical standards at `https://github.com/Riyoway/Development-Standards`. The local `.ai/standards/` directory is a **Git-ignored cache**, not project source.

For a NEW project, read the canonical repository before choosing project conventions. On a fresh clone with no `.ai/standards/`, use authenticated GitHub access or run the canonical `scripts/apply.ps1` locally. If access is unavailable, say which standards could not be read; never pretend they were loaded.

## Before changing anything

1. Read `PROJECT-STANDARDS.md` and local README; ensure `.ai/standards/` is present or use authenticated access to canonical standards.
2. Inspect current source, `git status`, branch, and related behavior; do not guess from filenames alone.
3. Read relevant shared standards:
   - `.ai/standards/00-principles.md` — decision priorities
   - `.ai/standards/01-workflow.md` — workflow
   - `.ai/standards/02-ui-ux.md` — **UI work**
   - `.ai/standards/03-architecture.md` — **code / architecture**
   - `.ai/standards/04-quality.md` — **verification**
   - `.ai/standards/05-agent-policy.md` — autonomy and safety
   - `.ai/standards/06-repository.md` — **Git / repository / release**
   - `.ai/standards/07-github-workflow.md` — **GitHub Issue / branch / PR / review / CI / merge**
   - `.ai/standards/08-project-operations.md` — **Project operating profile / project start**

## Default constraints

- Implement the user's requirements, not imagined product features.
- Keep changes focused; preserve existing architecture and any user edits.
- No filler text, dummy interactions, unrequested UI, gratuitous decoration or dependencies.
- For a NEW UI with no palette specified, use white/black/gray neutrals, blue for primary actions, red for errors/danger, and green for success/status. Use additional semantic colors only when justified. Established brand/reference or explicit user direction takes precedence. Never mandate font sizes, a specific layout, or a UI library. Enforce readability, accessible interactions, clear hierarchy, natural copy, and real screen verification.
- Simple UI copy does not mean unfinished visual design: avoid generic AI-slop UI and leverage appropriate vetted OSS/components when quality improves.
- Preserve feature parity and behavior across existing Web/Desktop variants unless the task explicitly changes them.
- Design every screen for a first-time user with no knowledge of development history. When removing a feature, remove its UI and explanations; **never add a notice saying the removed feature no longer works**.
- Never copy user requests, developer instructions, changelog remarks or AI commentary into product UI. Keep user-facing language short, natural and necessary; make navigation self-evident through layout, controls, and labels, not verbose coaching.
- For UI changes verify rendered screens and real interactions in the applicable app/browser. Compare reference material carefully when reproduction is required.
- Run relevant checks; do not report any unexecuted check as passing.
- Do not push, publish, deploy, release or perform destructive operations unless asked.
- Report changes, verification and remaining limitations concisely.

## Precedence

User's explicit instructions → project-specific rules and actual product requirements → shared standards → generic conventions, subject to safety/legal requirements.

Where the standard lacks a product-specific value (brand, tokens, framework, tests, commands), refer to `PROJECT-STANDARDS.md`. Do not invent a universal requirement.
