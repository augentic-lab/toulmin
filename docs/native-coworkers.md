# Native co-workers (CW1 design)

Status: CW1 design written 2026-12-18 after the researcher asked for an advanced
assistant that "shares the same worktree but must carry context and receipts", named
co-worker ("按你的建议，开始写 CW1 设计"). The researcher accepted D1–D8 and authorized
CW2 and CW3 ("按你的建议，全部接受，开始 CW2 和 CW3"); both are implemented with fake
AoE/native clients on temporary source-backed fixtures (see "Implementation notes").
CW4 (agent-run trial) and researcher usability acceptance remain pending.

## Why

GM3 assistants start in their own `runs/assistants/NAME/drafts/` directory, receive no
source or records write grant (`assistants.py`: "Primary source-write grants do not apply
to assistant sessions") and are told to treat code as read-only. Native CLIs therefore
see only the drafts directory as their workspace: a Codex assistant can normally write
nothing else and an Antigravity or Claude assistant may need repeated approvals to read
the code. That fits discussion and drafting, but not a second agent that edits and tests
the same code alongside the primary.

Without Toulmin the researcher can already run `aoe add CODE_DIR --tool codex -y`. That
session receives no context, no receipt, no role guidance and is invisible to
`toulmin aoe status/assistants`, and nothing tells it the research records are read-only.
A co-worker is the Toulmin-managed form of that session.

## Roles after CW

| Role | Native cwd | Writes (by guidance) | Context and receipt | Count |
|---|---|---|---|---|
| primary | the scope's working source (records root when none) | code, records via proposals, notebook, handoff drafts | strict, current-source | one per scope |
| co-worker (new) | the primary's working source, shared | code in the shared worktree and its own drafts | own token, advisory updates | named, any number |
| assistant | its own drafts directory | its own drafts only | own token, advisory updates | named, any number |

The co-worker writes code but has no more research authority than an assistant: formal
objects, PROJECT.md, Brief, stage, handoffs and decide remain the primary's proposals
and the researcher's rulings.

## Researcher workflow (proposed)

```sh
toulmin open PROJECT --coworker impl            # create or reuse, attach
toulmin open PROJECT --coworker impl --agent claude --model ...
toulmin aoe assistants PROJECT                  # lists primary, co-workers and assistants
toulmin aoe status PROJECT --coworker impl
toulmin aoe refresh PROJECT --coworker impl
toulmin aoe share PROJECT --coworker impl --input projects/PROJECT/runs/assistants/impl/drafts/result.md
```

Creating a co-worker shows, before anything is launched:

```text
Co-worker impl will edit the primary's working tree directly:
  /home/…/Ascend-NPU-Memory-Exploits (git: new-design, 3 files uncommitted)
  Primary: codex · running   Other co-workers here: none
  Its edits are not separated from the primary's; review `git diff` before committing.
Type the co-worker name to confirm:
```

Non-interactive creation needs `--shared-worktree-ok`. Reopening an existing co-worker
does not ask again; it prints the shared path and the same one-line warning.

## Decisions for review

| # | Decision | Recommendation |
|---|---|---|
| D1 | Name and entry | Role `co-worker` in text, flag `--coworker NAME` (no hyphen, easy to type). Same name rules and namespace as assistants, so one name is never both. `agents.toml` gains `role = "coworker"` for the OE1 menu. |
| D2 | Where it works | Only in source-backed scopes: cwd is the primary's resolved working source, identity-pinned. Without a working source (primary cwd is the records root) creation is refused, because the co-worker would then share the research records directory. Project scope first; workspace scope later (CW-W). |
| D3 | Native permissions | Same launch shape as a new primary in that scope: cwd = working source, records root as the added directory (needed for its drafts and receipt commands). For Codex, the existing `--codex-sandbox workspace-write\|inherit` choice applies to co-workers too and is stored per co-worker. Toulmin never adds yolo/skip-permission arguments; the native trust and approval prompts stay with the researcher. |
| D4 | Research records | Read-only by guidance, exactly as for assistants: no objects, PROJECT.md, Brief, notebook, handoffs, outcome files, decide, review rounds, Chief or task applies. Its own `runs/assistants/NAME/drafts/` and `toulmin aoe share` return results. Guidance is not an OS sandbox; this is stated in its context. |
| D5 | Context and receipt | Its own context archive, token and `ack --coworker NAME`, like an assistant. Context adds the source pin at snapshot time and a "shared worktree" section (path, branch, other sessions here). Updates are advisory (OE-C1): new project data or source commits show "updates available" and never block acknowledgement of the intact snapshot. Archive integrity, identity, cwd pin and token checks stay strict. |
| D6 | Git ownership | It may edit, build and test in the shared tree, but does not commit, push, switch branches, rebase, stash or reset unless the researcher asks in that conversation. Commits stay with the primary or the researcher. Its share note lists the files it changed (self-reported) plus `git status --porcelain` at share time, labelled as not attributable per session. |
| D7 | Visibility and warnings | Creation requires typing the co-worker name (see the workflow above). `aoe status`/`assistants`, the project card session line and the primary's status show who shares the worktree. The primary's guide gains a short section: other sessions may edit this tree; check `git diff` before committing; do not revert unexplained changes without asking. Guide freshness delivers it on the next explicit refresh. |
| D8 | Files and compatibility | Reuse the assistant machinery: binding in `projects/P/.aoe/assistants/NAME/`, archives/drafts/notes in `projects/P/runs/assistants/NAME/`; the immutable identity record (`"role": "assistant"` today) gains `"role": "coworker"` plus the source identity pin. No L1/L2 change and no migration. Older Toulmin versions reject the unknown role rather than treating a co-worker as an assistant; old assistant and primary bindings are unchanged. |

Rejected alternatives: a separate git worktree per co-worker (the researcher explicitly
wants the same tree; parallel trees remain available through `aoe add -w`, Chief and
`task`); promoting an existing assistant in place (role changes stay explicit: archive
and create); automatic yolo (permission choices stay with the operator).

## Lifecycle

- Primary replacement: co-workers stay bound. If the new primary resolves a different
  working source or the pinned source identity changes, the co-worker is refused on
  reopen with "working source changed; archive it and create a new co-worker".
- Removal: archive through AoE as for assistants; `workspaces remove` already discovers
  assistant bindings and blocks on running sessions.
- Grouping: created in the primary's AoE group (OE2/OE-M1 rules).
- Chief and `task` use their own worktrees and are unaffected.

## Risks the researcher accepts by using one

- Two agents can edit the same file at once; there is no lock and none is possible
  across native CLIs. Ask one agent to work in different files or take turns.
- Build artefacts, formatter runs and test outputs of one agent change the other's view.
- Guidance does not stop a determined agent from writing research records; `toulmin
  status` validation and git history show it afterwards.

## Implementation slices (each needs authorization)

| Slice | Content | Verification |
|---|---|---|
| CW2 | Role `coworker` in identity/binding, `--coworker` on open/status/refresh/ack/share, shared-source cwd and launch policy, creation confirmation, refusal without a working source, co-worker guide and context section | Temporary source-backed fixtures with fake AoE/native clients; v3/v4 primaries; refusals; identity pins; compatibility of existing assistants |
| CW3 | Visibility: assistants listing, status lines, project card session line, primary guide section; `agents.toml` role and OE1 menu | Same fixtures; guide-freshness check |
| CW4 | Agent-run trial on a temporary source-backed workspace: primary and one co-worker editing one repository, receipts, share with git status | Evidence under `~/notes/toulmin/`; not acceptance |

Researcher usability acceptance on a real project remains the researcher's ruling.

## Implementation notes (CW2/CW3, 2026-12-18)

- Code: `AoECoworker` in `src/toulmin/application/assistants.py` (a subclass of the
  assistant), `helper()`/`helper_role()` select the saved role, `coworker-guide.md` is
  its guide. CLI: `--coworker` on `toulmin open`, `aoe open/bind/status/refresh/ack/share`;
  `--shared-worktree-ok` for non-interactive creation.
- Files: the identity record `projects/P/.aoe/assistants/NAME/assistant.json` has
  `"role": "coworker"`, `cwd` (the working source), its filesystem identity, `source_id`
  and `source_identity`; bindings stay version 2. `launch.json` beside it holds the
  co-worker's Codex choice. Older Toulmin versions see a role mismatch and refuse.
- Codex choice (D3): an explicit `--codex-sandbox`, else the co-worker's saved choice,
  else `inherit` (no sandbox argument), asked interactively at creation. It is never
  inherited from the primary's saved choice, so a co-worker never gets more than asked.
- Checkout guard: the primary and the project's bound co-workers may share the working
  source; any other live session there is still a conflict. A co-worker left behind by a
  source change keeps its session claim but does not block the primary.
- Visibility (D7): `aoe assistants` lists `co-worker NAME` with the shared path; a co-worker
  screen states its role and the shared tree; the primary's AoE project screens print
  "Shared working tree: co-worker(s) …". The project card itself has no session line, so
  the notice sits above the card instead of in it. The primary guide (`project-guide.md`)
  names co-workers and the git rules; guide freshness delivers it on explicit refresh.
- OE1: `agents.toml` accepts `role = "coworker"`; the menu offers it and refuses to change
  an existing name's role.
- Workspace-scope co-workers (CW-W) are not built and are refused.
