# Toulmin

Toulmin is a research workbench for one researcher. You think through a research direction
with an AI agent (Codex, Claude or Gemini through Antigravity CLI) in a terminal session; Toulmin keeps the outcome in plain
files — the direction, shared materials, session summaries and, per project, the Claims,
Evidence and Objections — and changes them only when you decide. Agents propose; you confirm.

## Requirements

- Linux, Python 3.12+ and [uv](https://docs.astral.sh/uv/).
- Agent of Empires (`aoe`) installed and configured; it runs the agent sessions in tmux.
- The Codex CLI or Claude Code, installed and logged in.

## Install

From this repository:

```sh
uv sync --locked
ln -s "$PWD/.venv/bin/toulmin" ~/.local/bin/toulmin   # any directory on your PATH
toulmin --help
```

Optional preferences (`~/.config/toulmin/config.toml`; check with `toulmin config show`):

```toml
actor = "Your Name"     # recorded as who confirmed a decision
[aoe]
agent = "codex"         # or "claude"
attach = true           # enter the session after `toulmin open`
```

## Quick start

```sh
mkdir -p ~/research/my-topic && cd ~/research/my-topic   # a new, empty directory
toulmin open        # answer y: creates the workspace and opens the agent session
```

1. Tell the agent your question, constraints and what you already know. When a direction is
   settled, it proposes a change to `WORKSPACE.md`.
2. In a second terminal in the same directory, run `toulmin decide` and apply or reject what
   it shows. Nothing changes until you do.
3. To finish, ask the agent to end the session (it drafts a summary), then `toulmin decide`
   once more. The next session continues from the files.

For the full research workflow (question first, promoting results, reviews, Chief and
verification), read the [user guide](docs/user-guide.md).

## Daily use

| When | Command |
| --- | --- |
| Start or resume | `toulmin open` in the workspace; from elsewhere it lists your workspaces, or `toulmin open --in NAME` |
| Find a project | `toulmin projects` (or `--in WORKSPACE_NAME_OR_PATH`); interactive `toulmin open` offers workspace and project conversations |
| Something awaits your review | `toulmin decide` (in your own terminal; each proposal shows a short summary, `v` shows all of it, `--full` always prints everything); it ends with each project's next moves and offers to tell the project session what you decided (`--notify`/`--no-notify` skip the question) |
| A review repeats an existing Objection | Recommend `duplicate` with its O-ID; choose duplicate in `decide`, or `toulmin intake NAME OUTPUT --duplicate LABEL=O-NNN --confirm`. It creates nothing and calibration excludes it from adoption/rejection rates. |
| Considering another review round | Add new Evidence or a substantive Claim revision first. With no new material, review previews warn about repeats; you can still apply. Independent reviewer inputs are unchanged. |
| After a stage ruling | ask the agent for a handoff, `toulmin decide`, then archive the old session and `toulmin open NAME --new-session` (decide prints both commands) |
| Hand a ready Spec to Chief | agent: `toulmin draft build NAME --spec S-NNN [--repo PATH]`; researcher: apply in `toulmin decide`, keep `chief watch` running and approve tests in `chief inbox` |
| Bring a Chief result back | `toulmin decide` offers done/abandoned tasks; or preview `toulmin build import NAME S-NNN` and apply with `--confirm`. Done drafts Decision → Evidence → ruling; each is decided separately. `map` shows reported Chief state. |
| Independently check an imported implementation | Apply Verify in `toulmin decide`, or preview `toulmin build verify NAME S-NNN` and execute with `--confirm`. Runs frozen checks in a fresh clone, as you, without network isolation; passing results propose Decision → verified Evidence → passed ruling. |
| End of a session | ask the agent to end it, then `toulmin decide` |
| Fresh conversation (context full, next day) | `toulmin open --new-session` |
| Where things stand | `toulmin status` |
| Keep machine settings local | Put Chief repository paths in `tools/chief.local.toml`; `status` and `open` show offline ignore/index/config migration advice. Native bindings and local TOML files stay outside the research Git history. |
| Sync readiness | `status` and `open` show branch, dirty files and ahead/behind from local refs, with the last-fetch age. Behind/diverged warnings also appear before `decide`; Toulmin never fetches. |
| Preserve reviewed work in Git | Researcher: `toulmin commit` previews paths and a file-derived message; `--message TEXT` replaces its subject; `--confirm` commits. Agents never commit or push. Run `git push` yourself. |
| What can happen next, live beside the agent | `toulmin map --watch` in a second terminal or tmux pane (`toulmin map` for one view). It shows the project card: the question, each Claim's state, the main doubts, what waits in decide and up to three next moves. `--full` shows gates, the whole argument tree and sources (`--provenance` adds which review raised each Objection); `--claim C-NNN` one Claim. Colour only in a terminal; `NO_COLOR=1` turns it off |
| How often each model's review findings were adopted, and the tokens each spent | `toulmin calibration` (`--write` saves it under global/calibration/); review rounds also print per-session and total tokens (`usage.json` beside each output) |
| A concrete direction becomes a project | ask the agent to propose a child project, `toulmin decide`, then `cd projects/NAME && toulmin open` |

## Concepts

- **Workspace**: the directory `toulmin open` creates. `WORKSPACE.md` holds the confirmed
  direction; `shared/` holds materials; `sessions/` holds confirmed session summaries.
- **Child project**: `projects/NAME/`, with its own agent session and its own Claims,
  Evidence and Objections. Created only through a proposal you accept.
- **runs/**: everything an agent produces lands here first, as a draft or record.
- **Decisions**: only `toulmin decide` (or a command with `--confirm`) run by you changes the
  confirmed files. Agreeing in chat records nothing.
- Files are the only source of truth; every file is plain text you can read and edit.

## Removing a workspace

```sh
toulmin workspaces remove NAME_OR_PATH                     # preview: sessions, Chief tasks, what is lost
toulmin workspaces remove NAME_OR_PATH --archive ~/old.tar.gz --confirm
```

The preview lists the AoE sessions it will move to AoE's trash, Chief tasks tied to the
workspace, the git state and every `LOST:` item (no commits, no upstream, unpushed commits,
uncommitted files). It refuses while a session is running, a Chief task is unfinished or your
shell is inside the folder. `--confirm` asks you to type the folder name, writes the optional
archive, trashes the sessions, deletes the folder and drops it from `toulmin workspaces`. Code
repositories, Chief state and git remotes are never touched. `toulmin workspaces forget PATH`
only drops a list entry.

## Status

Workspaces, child projects, `toulmin open`/`decide` and the AoE entry are in use. Stage 2 is
accepted. Structured review, reviewer personas, model adapters, synthesis and
cross-validation (C1–C4) are implemented. The Python/Textual workspace supports durable
discussion and confirmed Brief proposals; TUI review/handoff integration and C5 remain
pending. See [TODO.md](TODO.md) and [PROGRESS.md](PROGRESS.md).

---

# Reference

The sections below document every command in detail. The Textual terminal workspace and the
native CLI with a project board are older interfaces that remain supported.

## Entry, decisions and preferences

`toulmin open` finds the nearest workbench at or above the current directory. In a terminal,
if the workspace has projects, it offers a numbered choice: `0` for the workspace conversation,
a project number, or `q` to quit (the default). Even a single project is an explicit choice.
`toulmin open NAME`, `--workspace`, and being inside `projects/NAME/` select a scope directly;
`--root` or `--in` selects the workspace directory and still offers the scope menu. A workspace
with no projects opens its workspace conversation directly. Without an interactive terminal,
the previous scope rules remain: an inferred child, otherwise the workspace, without prompting.
All paths delegate to the same `toulmin aoe open` operation; `--no-attach` still opens a session.
Initialization requires an explicit yes in a terminal and refuses unrelated, non-empty folders.
A legacy workbench can list/select projects but has no workspace conversation until adoption;
without a selected project in noninteractive use, it prints the `workspace adopt` preview.
When items await your decision it says so.

From anywhere else, `toulmin open` lists the workspaces it knows and asks which to open (in an
empty directory it also offers to initialize there):

```sh
toulmin open --in serving              # choose its workspace or a project (terminal only)
toulmin open --in serving scheduling   # its child project
toulmin open --in serving --workspace  # workspace conversation directly
toulmin projects                      # local projects: full goals, stages, pending proposals
toulmin projects --in serving          # list from anywhere; --root PATH also works
toulmin workspaces                     # known workspaces, last opened, pending decisions
toulmin workspaces forget PATH         # drop an entry; the folder is not touched
toulmin workspaces scan                # add workspaces that have sessions in your AoE profile
```

`projects` reads files only: it starts no Agent/Chief sessions and changes neither the
workspace nor the known-workspace registry. Its pending counts cover local research and
engineering proposals, excluding already decided outcomes. Handoff drafts and live Chief
result availability are not included; `toulmin decide` remains the full decision queue.
Damaged projects and unknown counts are diagnosed with exit code 1, never silently counted
as zero. Unavailable projects cannot be selected; the chosen charter is checked again after
the menu answer. No project is created or adopted by listing or selecting it.

The list is `~/.local/state/toulmin/workspaces.json` (or `$XDG_STATE_HOME/toulmin/...`). It is a
user-level cache, not research data: `init`, `open` and a confirmed `workspace adopt` add to it,
read-only commands never write it, and deleting it loses only the list. Entries are identified
by path, so two workspaces with the same name are told apart by path; every listing re-checks the
folder and marks moved or deleted ones as missing. A damaged list is reported, never rewritten.

```sh
toulmin decide        # in your own terminal, at the end of a session
```

`toulmin decide` shows every pending workspace change, child creation, project proposal (an
object draft, ruling, intake recommendation, review-round request, Brief or stage proposal
an agent put under `projects/NAME/runs/proposals/`, H3–H5; a review round starts, and the
stage changes, only when you apply it) and
handoff draft (workspace and project) with the same preview its own command prints, one at a
time, and asks
`[a]pply / [r]eject / [s]kip / [q]uit` (default skip; handoff drafts have no reject). Applying
calls the same function as the item's own `--confirm` command, with your configured actor and
`approval_text: "toulmin decide: a"`; rejecting asks for the recorded reason. A workspace
handoff drafted before a change you just applied is stale; decide redrafts it from the same,
unchanged summary and shows it again. Every handoff preview warns about workspace changes
applied since the last handoff that the summary does not cite (W8). A second
handoff after one applied in the same run is skipped as superseded. Without a terminal it only
lists the items. The individual `apply`/`create`/`reject`/`handoff --apply` commands still work.

Preferences live in `~/.config/toulmin/config.toml` (or `$XDG_CONFIG_HOME/toulmin/config.toml`),
outside every workbench:

```toml
actor = "Your Name"     # default for --confirmed-by
[aoe]
profile = "main"        # AoE profile for new sessions
agent = "codex"         # native CLI for new sessions: codex, claude or antigravity
attach = true           # attach after open
```

Precedence is command flag > saved binding (an existing session keeps its profile and agent) >
environment variable (`TOULMIN_ACTOR`, `AGENT_OF_EMPIRES_PROFILE`) > config > default. An
unknown key or invalid value stops the command; the file is never repaired. `toulmin config
show` prints each value and its source. Every command that takes `--root` also finds the
workbench above the current directory when `--root` is omitted, and says so on stderr when it
is not the current directory; an explicit `--root` (even `.`) is used as given. A configured
actor only supplies attribution: every application still needs `--confirm`.

Toulmin chooses the native CLI, not the model: the model is whatever that CLI is configured to
use. `aoe status` and `open` show it under BINDING as the native session reports it, e.g.
`Model: gpt-6-luna, effort medium (reported by the codex session log)`, or `not yet reported`
before the first turn. Only the model name and effort are read from `$CODEX_HOME/sessions/`
or `$CLAUDE_CONFIG_DIR/projects/` (defaults `~/.codex`, `~/.claude`); change the model in the
CLI's own configuration. A Tokens line shows the same log's totals for the bound session (input,
cached input, output and, when logged, the current context): a session near its context window is a
good moment for a handoff and `--new-session`.
Antigravity reports these through its scoped native status callback instead of a log
scan; cumulative cached input is shown as `not reported` when unavailable.

## Research sessions in AoE (lower-level commands)

Use AoE's native Codex, Claude or Antigravity/Gemini sessions with Toulmin's file-based research state.
This entry needs Python/Toulmin and an installed, configured AoE; it does not require Textual.
Create a workbench with `toulmin init` first. From a shell:

```sh
toulmin aoe open tail-latency --root /path/to/research --profile main --attach
```

For Gemini, add `--agent antigravity` to `open` (workspace or project) after installing
and signing in to `agy`. [GM2 native setup and recovery](docs/gemini-native.md) describes
its scoped launcher, status receipts and model/usage reporting. This is separate from
[GM1 independent reviews](docs/gemini-review.md). Unmanaged agy sessions cannot be bound.

Keep the primary and open a persistent collaborator for the same project:

```sh
toulmin open tail-latency --agy  # agy assistant named gemini; attach automatically
toulmin open tail-latency --assistant second-look --agent antigravity
toulmin aoe assistants tail-latency
toulmin open tail-latency --coworker impl --agent claude  # edits the primary's tree
```

For guided selection, run `toulmin open tail-latency` in a terminal. Select a current
conversation to continue, `n` to add an agent/model and choose primary or assistant, or
`e` to edit project preferences. A new agent defaults to assistant when a primary exists.
The menu saves reviewed preferences in `projects/tail-latency/agents.toml`. Later
`open` or interactive `aoe refresh` reads that file again and asks before applying a
selected change. Replacing the primary requires an applied project handoff and archives
the old conversation after confirmation; its history is retained. See the
[project agent entry contract](docs/project-agent-entry.md) for the configuration format.

Inside `projects/NAME/`, `toulmin open --agy` infers the project. The shortcut is built
in; no shell function is needed. Use `--no-attach` to print state without entering AoE.

Each named assistant has its own conversation, draft directory and checked context
receipt. It can explicitly `aoe share` a draft; the primary's next open/refresh reads
the latest published note as unconfirmed material. Native permissions remain in force;
assistants receive no additional source-write grant. See [native assistants](docs/native-assistants.md)
for sharing, recovery and the existing handoff before changing the primary.

A co-worker is a named helper for source-backed projects that edits the primary's
working tree directly, with its own context, receipt and drafts. Creation asks you to
type its name; it does not commit or push unless asked. See
[native co-workers](docs/native-coworkers.md).

Menu selection enters the chosen native terminal. Explicit flags and non-TTY calls keep
their direct behavior: `--attach` enters the terminal, otherwise the configured attach
preference applies. `--model MODEL_ID` selects a new conversation's native model; reuse
refuses a different requested ID. `--agy` attaches by default, while
`--no-attach` prints state and stays in the current shell. Native folder-trust,
login and update prompts remain yours to resolve. If AoE still reports `starting`, open that
AoE profile and follow the displayed `refresh` command. You can also ask the native agent to
read the displayed context file directly and run its receipt command. No private tmux server
or second Toulmin chat window is started.

If you already have a native research session in AoE, bind it without sending into a busy conversation:

```sh
toulmin aoe bind tail-latency --root /path/to/research --session SESSION_ID --profile main
```

Omit `--session` when invoking from inside the desired AoE session. Its directory must be the
workbench root or the selected project directory. Ask the agent to read the returned context
file and its snapshots; `bind` only prepares files. A session cannot be bound to two projects
in the same workbench. Use `bind --replace` for an intentional rebind, including after a move.

```sh
toulmin aoe status tail-latency --root /path/to/research
toulmin aoe status tail-latency --root /path/to/research --offline
toulmin aoe refresh tail-latency --root /path/to/research
```

The English card derives recorded object statuses, draft files, G1–G5 readiness (GATES, with a WARNING
when the stage is past a gate that does not hold) and
available actions from files; ACTIONS lists up to three suggested next moves from the same rule
table as `toulmin map` (who acts: the agent or you).
`RECORDED NEXT STEP` is historical guidance, not inferred current work. `--offline` needs no AoE;
`--json` exposes the same structured view. This is an on-demand card, not a persistent sidebar.
Existing TUI/native proposal trees are not included in its bounded draft inventory.

Context states distinguish prepared, submitted and acknowledged. A read receipt is an agent
report, not comprehension or research approval. File changes or a different native conversation
invalidate freshness. Refresh never revives a stopped session, submits occupied input, answers
permission menus or automatically retries uncertain delivery. Inspect before using explicit
`refresh --resend`; use `open --new-session` only after the old session is archived/deleted.
Repeated opening or refreshing unchanged submitted context does not send another prompt.

On a workspace root (`toulmin init ROOT`), omitting the project selects the shared workspace,
even when only one project exists; `--workspace` says the same explicitly:

```sh
toulmin aoe open --root /path/to/research --profile main      # Workspace: <name>
toulmin aoe open scheduling --root /path/to/research          # Project: scheduling | <name>
toulmin aoe status --workspace --root /path/to/research --offline
```

Each scope has its own binding (`.aoe/binding.json` for the workspace) and its own native
session; source-free sessions start at the records root and v4 source-backed sessions at their
explicitly selected checkout. One session never serves two scopes. The workspace context holds
WORKSPACE.md and the latest applied workspace handoff; a project context adds the read-only
WORKSPACE.md to its usual inputs, never workspace discussion or sibling histories. Existing
project bindings keep their version 1 form until an explicit `bind --replace` or
`open --new-session`.

Handoff uses the existing confirmation protocol, without automatically closing the AoE session:

```sh
toulmin aoe handoff tail-latency --root /path/to/research --input projects/tail-latency/runs/drafts/summary.md
toulmin aoe handoff tail-latency --root /path/to/research --apply projects/tail-latency/runs/ARCHIVE/draft.md --confirmed-by 'Your name' --confirm
```

There are three distinct files: a research proposal, a structured session summary supplied
to `--input`, and the generated handoff `runs/<archive>/draft.md` returned by that command.
Only the last is the `--apply` input. A file under `runs/drafts/` is not automatically a
handoff draft. Ask the agent to return the exact generated path; do not add YAML delimiters
to a proposal to make it pass validation. The summary format is defined in `roles/scribe.md`
and `framework/protocols.md` in the research workbench.

Inspect the returned draft before applying it. `TOULMIN_ACTOR` may supply attribution; it does
not supply confirmation. Closing a terminal never confirms a handoff or changes research stage.
Bindings live in the project's `.aoe/binding.json`; immutable context snapshots and read receipts
live under `runs/*-aoe-context-*/`. These are auxiliary records, not model-output Runs or a full
conversation archive. Existing research commands still archive/review/intake actual outputs.
AoE retains session ownership and native permissions: this entry does not reproduce the old
native wrapper's read-only mounts. Chief dispatch/import and research rulings remain separate.
Use `TOULMIN_AOE_COMMAND` to select one AoE executable when necessary; otherwise the local
`~/.local/bin/aoe` is preferred over PATH. Research bindings never change AoE configuration.

## Terminal workspace (older interface)

Install the optional interface and launch from the software checkout:

```sh
uv sync --locked --dev --extra tui
uv run --locked --extra tui toulmin tui
# Open a specific existing project:
uv run --locked --extra tui toulmin tui --root /path/to/research --project tail-latency
```

After activating the environment, `toulmin tui` works directly. Keep `--extra tui` on subsequent uv commands that synchronize the environment; a base-only sync may remove the optional interface.

Create or open a project, choose a configured model, and use **Send** to discuss your question. The conversation is the main workspace; the saved research state stays on the left and the Brief is on the right (F2 toggles it in smaller terminals). **Context** shows the saved inputs for the next message. **Propose Brief** makes a separate model call; edit its result, inspect **Changes**, then explicitly **Apply to Brief** or **Dismiss**. A pending proposal does not prevent further discussion. No Claim or stage change is required to chat.

Model tools must be installed and authenticated; configure aliases, model IDs and commands in the research workbench's `tools/models.toml`. Opening a project consumes no model quota. Send enables web research and downloads into a retained research workspace; Propose Brief drafts from supplied context. Exploration resumes the latest compatible native session; F3 shows details and offers rebuilding from files on the next Send. Brief authoring stays separate and ephemeral. Stop cancels only that project's request. Replies appear when the model finishes, without simulated streaming. Submitted turns, outputs, downloaded materials and Runs survive reopening. Incomplete requests require explicit Recover and are never automatically retried.

Read the [discussion workbench guide](docs/discussion-workbench.md) for context, recovery and limitations. Review, Claim intake, rulings and handoff still use the existing CLI commands; their TUI views explain availability. Set `TOULMIN_ASCII=1` for ASCII borders if needed. Opening a project never rewrites templates; interrupted setup can be resumed explicitly.

All interface labels are English. Keyboard navigation is available; F2 toggles the inspector and Ctrl+Q starts the exit flow. Terminal/IME and long-session usability still require researcher trial; headless tests do not establish those experiences.

For interface validation use `uv run --locked --extra tui pytest -q` and include the extra when running mypy. Base installation and CLI help continue to work without Textual. The selected dependency versions are recorded in uv.lock.

## Initialize a research workbench

A workbench starts as a shared workspace with no project, goal or Claim:

```sh
uv run --locked toulmin init /path/to/research --name "Serving Research"
uv run --locked toulmin status --root /path/to/research   # workspace view; no PROJECT
```

`WORKSPACE.md` starts with no confirmed direction. Rerunning init on a workspace reports it and
writes nothing. Existing workbenches are not upgraded by init; adopt them with a previewed plan
(contract section 12). Preview writes nothing and prints the exact plan and its digest;
confirming with that digest adds only the planned workspace files (WORKSPACE.md, record
locations, journal ignore patterns, the workspace contract and scope instructions in AGENTS.md:
replaced if pristine, a section appended if customized). Projects, objects, handoffs, bindings,
context archives, configuration and history are unchanged, and no model is started:

```sh
uv run --locked toulmin workspace adopt /path/to/research --name "Serving Research"
uv run --locked toulmin workspace adopt /path/to/research --name "Serving Research" \
  --plan-digest <digest> --confirmed-by "Your Name" --confirm
```

A plan with conflicts (existing root runs/ or sessions/ data, an edited contract copy, an
existing scope section) cannot be confirmed; a changed workbench makes the old digest stale.
Existing project native contexts become stale afterwards because they now include WORKSPACE.md.

The direction and shared resource descriptions change only through a reviewed packet. Write a
change input under `runs/drafts/` (contract section 7.1), then:

```sh
uv run --locked toulmin workspace propose --root /path/to/research --input runs/drafts/direction.md
uv run --locked toulmin workspace apply --root /path/to/research --draft runs/<stamp>-proposal-<hex>
uv run --locked toulmin workspace apply --root /path/to/research --draft runs/<stamp>-proposal-<hex> \
  --confirmed-by "Your Name" --confirm
uv run --locked toulmin workspace reject --root /path/to/research --draft runs/<stamp>-proposal-<hex> \
  --reason "Not yet." --confirmed-by "Your Name" --confirm
```

Propose and preview write nothing outside the packet; apply publishes exactly the reviewed diff
and a receipt. A registered resource is a located, versioned description, never Evidence.
A workspace session ends with a handoff drafted from a structured summary (contract
section 8). Confirming it records the session in `sessions/` and updates only the recorded next
step; it approves no direction, resource or project:

```sh
uv run --locked toulmin aoe handoff --workspace --root /path/to/research --input runs/drafts/handoff.md
uv run --locked toulmin aoe handoff --workspace --root /path/to/research \
  --apply runs/<stamp>-handoff-<hex>/draft.md --confirmed-by "Your Name" --confirm
```

A child project is created only from a reviewed packet (contract section 9). The creation
input under `runs/drafts/` holds the question, motivation, included and excluded scope,
unresolved assumptions, carried sources and resource pins, and the initial Brief as its body; no
Claim or methodology is required. Propose and preview create nothing; confirming publishes the
whole child in one step (explore stage, empty collections, `runs/creation/` provenance) and a
receipt in the packet directory:

```sh
uv run --locked toulmin project propose scheduling --root /path/to/research --input runs/drafts/scheduling.md
uv run --locked toulmin project create scheduling --root /path/to/research --from runs/<stamp>-project-<hex>
uv run --locked toulmin project create scheduling --root /path/to/research --from runs/<stamp>-project-<hex> \
  --confirmed-by "Your Name" --confirm
uv run --locked toulmin project reject scheduling --root /path/to/research --from runs/<stamp>-project-<hex> \
  --reason "Not yet" --confirmed-by "Your Name" --confirm
```

Creation starts no model session and leaves the workspace conversation as it was. Open the child
separately with `toulmin aoe open scheduling --root /path/to/research`; if that launch fails, the
child stays valid and only the open is retried (`--new-session` when AoE shows no session).
An occupied name is refused, never replaced; an interrupted create finishes when rerun.

The legacy route still creates a template project in a non-workspace workbench:

```sh
uv run --locked toulmin init /path/to/research --project tail-latency
uv run --locked toulmin init /path/to/research --project second-project
```

Requires local Git and a filesystem supporting symbolic and hard links. The command creates research AGENTS,
a CLAUDE symlink, Gemini settings, framework/, roles/, global/ and project directories, and initializes a separate Git repository without a commit.
Invoke models manually, following the generated AGENTS and reviewer/scribe role contracts.

Reinitializing identical content writes nothing. Any conflicting target file causes an error and is preserved.
Adding a project neither checks nor rewrites other projects' files; global templates still undergo the same conflict checks.
Directory symlinks are rejected. CLAUDE.md must be a relative link to the root AGENTS.md.
Ordinary write failures roll back additions from that invocation; after a forced process termination, inspect remaining files before retrying.

## Create a confirmed object

Generate a draft skeleton, fill every `<fill: ...>` value, then confirm intake:

```sh
uv run --locked toulmin draft claim tail-latency --root /path/to/research
# prints e.g. projects/tail-latency/runs/drafts/claim-20261102T140000Z.md
export TOULMIN_ACTOR="Researcher"   # optional default for --confirmed-by
uv run --locked toulmin new claim tail-latency --root /path/to/research \
  --input projects/tail-latency/runs/drafts/claim-20261102T140000Z.md --confirm
```

The skeleton lists required fields with their allowed values, so formats.md is only needed for details.
Project agents draft the proposals `toulmin decide` offers the same way, prefilled from the files:
`draft ruling NAME --object O-001 [--object O-002] [--status S]` (one ruling may cover several
objects of one kind), `draft intake NAME --run R-NNN` (every undecided review draft label),
`draft review NAME`, `draft brief NAME --section "Kill criteria"` (with brief.md's digest and the
section's current text) and `draft stage NAME [--to STAGE]`. Decide refuses a proposal that still
contains a `<fill: ...>` value. Project session contexts carry a compact `guide.md` describing
the loop and these commands.
Intake rejects any value or body section that still contains `<fill: ...>`. `--input` may also be an absolute path inside the workbench.
`--confirm` is always required; `--confirmed-by` overrides `TOULMIN_ACTOR`, and one of them must be present.

A hand-written draft works as well, for example `projects/tail-latency/runs/drafts/claim.md`:

```markdown
---
source: {kind: human, actor: "Researcher"}
type: problem
importance: core
---
## Statement
Queueing delay is the main source of tail latency in the target trace. (Example: a proposition to validate.)
```

```sh
uv run --locked toulmin new claim tail-latency --root /path/to/research \
  --input projects/tail-latency/runs/drafts/claim.md \
  --confirmed-by "Researcher" --confirm
```

The command prints the new file's root-relative path. Intake generates the ID, creation time (whole seconds, UTC) and confirmation record without modifying the draft; the generated header lists fields in contract order.
Supported types: claim, evidence, objection, decision, exploration, spec, run. See the [format contract](docs/formats.md) for fields.
For model output, archive the raw response and record a Run first, then trace its provenance through source.ref/path. Run outcomes must explicitly be completed or failed.
Local file paths are relative to the workbench root; cross-project object references use project/ID.
An existing `.toulmin-new.lock` causes failure and is preserved. Confirm no writing session is active and inspect remaining files before recovery; the tool never removes another session's lock automatically.

## Prepare an independent review

Each independent role file in `roles/` lists the files its session receives. Reviewer personas (`reviewer-skeptic`, `reviewer-industry`, `reviewer-theorist`, `reviewer-why-not-x`) extend `roles/reviewer.md`; `synthesizer.md` compares review outputs.

```sh
uv run --locked toulmin inputs tail-latency reviewer-skeptic --root /path/to/research
uv run --locked toulmin draft run tail-latency --root /path/to/research --role reviewer-skeptic
```

`inputs` prints the brief, current Claims (superseded ones are left out) and the role contracts; `--claim C-002` (repeatable) selects Claims.
`draft run --role` writes the same list into the Run draft, so `input_files` is not retyped. Manifests cannot name sessions, handoffs, Runs, Decisions, Objections or other projects.

## Run automated reviews

`tools/models.toml` names the models (`[models.<name>]` with adapter `claude-code`, `codex` or `antigravity`), the default personas and models, the run cap, parallelism and timeout.

```sh
uv run --locked toulmin review tail-latency --root /path/to/research --dry-run
uv run --locked toulmin review tail-latency --root /path/to/research \
  --personas reviewer-skeptic,reviewer-theorist --models claude,codex --confirm
```

Each persona × model pair runs once in a fresh, tool-free (Claude Code) or read-only sandboxed (Codex) session, from an empty temporary directory, with the persona's manifest files inlined in the prompt.
Every session becomes a Run with `prompt.md`, `output.md` and, on failure, `tool.log`; failures and timeouts are recorded as failed Runs and make the command exit 1. Reviews use subscription quota: the plan is printed first and `max_runs` caps one round.
review never writes Objections; take drafts in with `toulmin intake`.
Codex loads `$CODEX_HOME/AGENTS.md` in every session, so the template points Codex at a review-only home (`env = { CODEX_HOME = "~/.codex-toulmin" }`). Log in there once with `mkdir -p ~/.codex-toulmin && CODEX_HOME=~/.codex-toulmin codex login`; review refuses to start if that home holds AGENTS.md or is not logged in.

Optional Gemini reviews use `adapter = "antigravity"` and the logged-in `agy` CLI,
with a fresh HOME, denied tool access and an explicit model from `agy models`.
See [Gemini review setup and boundaries](docs/gemini-review.md). Gemini is opt-in for
rounds; [native `toulmin open` support](docs/gemini-native.md) is a separate integration.

## Synthesize and cross-validate

```sh
uv run --locked toulmin synthesize tail-latency R-002 R-003 --root /path/to/research --confirm
uv run --locked toulmin crossval tail-latency projects/tail-latency/runs/drafts/question.md \
  --root /path/to/research --confirm
```

`synthesize` gives one fresh session the brief, current Claims and exactly the named Runs' outputs, and asks it to place every `R-NNN/label` into disagreements (listed first), agreements or singletons.
The synthesizer model rotates through `[review] models` across a project's syntheses (`--model` overrides; the Run records which and why).
`crossval` sends one question from `runs/drafts/` to each model independently, then synthesizes their answers. Neither command writes Objections: take drafts in from the original review output a group cites.

## Take in review drafts

A reviewer following `roles/reviewer.md` ends its output with a fenced `yaml` list of drafts (label, target, severity, content, grounds, uncertainty).
After archiving the output and recording its Run, choose drafts by label:

```sh
uv run --locked toulmin intake tail-latency \
  projects/tail-latency/runs/20261102T142016Z-review/output.md --root /path/to/research \
  --take draft-1,draft-3:minor --reject "draft-2=duplicates draft-1" --partly draft-4=O-007 --confirm
```

Each taken draft becomes an open Objection citing the Run and output; `LABEL:SEVERITY` overrides the severity and records the draft as partly taken.
`--partly` links an Objection you wrote by hand from that draft. Rejections need a reason. Outcomes go to `intake.md` beside the output and are never changed; replays report `already-...`.
Unlisted drafts stay pending, and status names them once the archive has an intake record. Nothing is written if any choice is invalid.

## Record a ruling

After writing a Decision whose `related` list names the object, record the researcher's choice:

```sh
uv run --locked toulmin rule tail-latency O-001 --root /path/to/research \
  --status answered --decision D-001 \
  --response projects/tail-latency/runs/drafts/o1-response.md --confirm
```

Every status change needs an active Decision naming the object; the command appends it to the object's `decisions`.
`--response`/`--ruling` (Objections) and `--section Invalidation=FILE` / `--section Rationale=FILE` add text to that section without deleting earlier text.
A Response alone needs no Decision. Run outcomes cannot be changed.
`--superseded-by`, `--adopted-as` and `--evidence` set the links that superseded, adopted and passed statuses need; rule never replaces an existing link.

To revise a Claim, supersede it instead of rewriting its Statement:

```sh
uv run --locked toulmin rule tail-latency C-001 --root /path/to/research \
  --status superseded --superseded-by C-004 --decision D-003 --confirm
```

D-003's `related` must list both C-001 and C-004. Objections and Evidence stay on C-001; status lists `C-001 -> C-004` under `Superseded:` and points each dependent at C-004.
The command preserves comments and other text, writes atomically, and prints status notices for the object and its target Claim.

## Inspect status and consistency

```sh
uv run --locked toulmin status tail-latency --root /path/to/research
uv run --locked toulmin status tail-latency --root /path/to/research --verbose
```

`--verbose` (`-v`) also prints the first paragraph (shortened to 100 characters) of each Claim statement and open Objection, the root-relative path of the last applied handoff, and settled Objections with the Decisions that ruled them.

Shows the stored stage, next step, Claim statuses, counts of valid verified supporting evidence, and open objections ordered fatal/major/minor.
Open-objection presence and eligibility for supported are reported separately; a minor objection can coexist with eligibility.
Gaining or losing eligibility produces a manual-review notice. Stored statuses and stages are preserved.
A Gates block reports G1 (entering critique) and G2 (entering brief-final) readiness item by item:
G1 needs a current core Claim of each type problem, magnitude, mechanism and novelty; G2 needs no open
fatal or major Objection, verified supporting Evidence or a `validation_plan` for every current core
Claim (a refuted one never qualifies), and written Kill criteria in brief.md; deferred fatal or major
Objections are named there as advice. G3 (entering build) needs every Spec to target a current Claim and
name runnable acceptance checks (commands in backticks or a code block); G4 (entering accept) needs every
Spec `awaiting-acceptance` or `passed` with supporting test Evidence listed; G5 (entering done) needs every
Spec `passed` with verified Evidence on its Claim from a Run whose role is `verifier` (an independent
check, archived by hand). G3–G5 are folded to one line while more than a stage ahead (`--verbose` shows
them). A gate the recorded stage has passed but that does not hold prints a Warning, here, on the card
and in the map. Readiness is unknown while data is invalid. It is a report, never a stage change: the
stage moves only by your ruling.

Checks cover the selected project's seven object types, PROJECT, explicit brief references and direct cross-project references.
They do not scan other projects for incoming evidence/objections or infer semantic consistency between brief prose and evidence.
References in fenced code blocks or examples indented by four spaces/a tab are skipped.
Corrupt files, broken references, invalid IDs/statuses, missing directories or creation locks cause exit 1 and unknown conditions; counts then cover only validated records.
Ruling notices on valid data exit 0; argument-usage errors exit 2. The command writes no objects, caches, indexes or Git metadata.

## Handoff and recovery

```sh
uv run --locked toulmin handoff tail-latency --root /path/to/research
uv run --locked toulmin handoff tail-latency --root /path/to/research \
  --apply "projects/tail-latency/runs/<generated-directory>/draft.md" \
  --confirmed-by "Researcher" --confirm
```

The first command only creates a reviewable draft. Its printed root-relative path can be passed directly to --apply; replace the example directory with the actual output.
Without session content, it records unknown information explicitly rather than inferring completed work.
For an actual handoff, use `--input <root-relative-summary-path>`. YAML may contain session_id (null if unknown), recent_decisions (existing Decision references)
and next_step; the body must contain Done, Decisions and Open questions. The command adds a Next step section pointing to metadata to avoid duplicate facts.
Review the generated draft before applying it. Application updates only PROJECT's recent decisions, next step and handoff pointer, preserving its body, comments and stage.

After interruption, rerun the same --apply command to finish from the complete recovery record. Repeated application returns the existing record without appending again or reverting the next step.
If PROJECT differs from the draft's baseline, the journal is corrupt or a session file conflicts, recovery records are preserved and overwriting is refused.
While pending, status reports incomplete data. Do not delete the journal or edit PROJECT during application.
Handoff writes currently require POSIX file synchronization, atomic rename, hard links and flock. They invoke no model and make no automatic Git commit.

See the [manual acceptance record](docs/manual-acceptance.md) for the accepted trial, its retrospective and a reusable two-day checklist.

## Development

Requires Python >=3.12 and uv. `.python-version` pins the development interpreter to the 3.12 series.

```sh
uv sync --locked --dev
uv run --locked toulmin --help
uv run --locked pytest -q
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src/toulmin
```

On this machine, uv/Python are installed under the Git-ignored `.tools/` to avoid changing the system interpreter or shell configuration.
Set the following in the current shell if using that installation; machines with uv already installed do not need these settings:

```sh
export PATH="$PWD/.tools/bin:$PATH"
export UV_CACHE_DIR="$PWD/.uv-cache"
export UV_PYTHON_INSTALL_DIR="$PWD/.tools/python"
```

### Shell activation troubleshooting

From the software checkout, `source .venv/bin/activate` should make `toulmin` available.
If it disappears at the next zsh prompt, a `pyenv-virtualenv` prompt hook may be deactivating
the externally managed environment. This was reproduced on this host: activation succeeded,
then `_pyenv_virtualenv_hook` removed it. For the current zsh only:

```zsh
precmd_functions=(${precmd_functions:#_pyenv_virtualenv_hook})
source .venv/bin/activate
command -v toulmin
toulmin --help
```

This temporarily disables pyenv's automatic prompt switching in that shell; a new shell
loads its normal hooks again. It changes neither `.zshrc` nor the system Python. Alternatively,
run `.venv/bin/toulmin` directly from the checkout without activation. Do not recreate the
environment merely because a shell hook has removed its PATH entry.

## Project documentation

- [Python/Textual TUI design](docs/tui-design.md): approved workflow, architecture and implementation plan.

- [User guide](docs/user-guide.md): the day-to-day research workflow.
- [Design](docs/design.md), [L1 formats](docs/formats.md), [seven object examples](docs/format-examples.md), [L2 protocols](docs/protocols.md), [workspace-first file contract](docs/workspace-formats.md).
- [Repository rules](AGENTS.md), [implementation tasks](TODO.md), [session progress](PROGRESS.md).

Maintain documentation, templates and progress records in English. Conversation follows the user's language.
The published templates framework/formats.md, format-examples.md, protocols.md and workspace-formats.md are copies of their namesakes in docs/.
Synchronize them when editing contracts; tests check equality, and the installed CLI does not depend on the source checkout.

Dependencies point downward: `cli` (L3) → `protocols` (L2) → `core` (L1); L3 may also use L1 directly.
Core and protocols do not depend on Typer, specific model tools or networking. Research workbench templates and the software development repository are managed separately.

## Native CLI with a project board (older interface)

Open a project in the TUI and press **F4 Native CLI**, or run:

```sh
uv run --locked --extra tui toulmin native my-topic --root /path/to/workbench --agent codex
```

Discuss in the native CLI, ask for `draft.md`, exit the CLI, then confirm **Apply to Brief**
on the project board. Requires Linux, tmux and bubblewrap for new sessions. The returned draft
and input snapshots are archived as a Run; the full native conversation is not captured.
See [native workspace usage and recovery](docs/native-workspace.md).

## Continue an existing project

Keep the code repository in place and establish shared understanding in a separate workspace:

```sh
toulmin onboard /path/to/existing-code --root /path/to/research --init
toulmin decide --workspace --root /path/to/research
toulmin open --workspace --root /path/to/research
```

This creates zero projects. Add explicit `--project NAME [--project-input FILE]` for one
independent topic during intake, or use an existing selected workspace without --init for
mode C. Overall understanding/shared sources belong to the workspace; ordinary discussion,
maintenance and engineering need no placeholder child, Claim or Spec. Native source selection,
permissions, Chief kickoff and scientific approval remain separate choices.

Intake checks creation inputs and carried-source metadata before packet preparation.
Ordinary pre-seal failures are preserved outside the decision queue with a diagnostic and
retry instructions. See [input preflight and failed preparation](docs/onboarding.md#input-preflight-and-failed-preparation-pf1).

For a new external-source Codex scope, choose `--codex-sandbox workspace-write` or `inherit`
once explicitly or in the terminal. New v4 context keeps local paths/manifest/ack in ignored
.aoe metadata; read the announced local.json for its executable receipt command. Working-source
changes never redirect a live session. Legacy source/catalog/binding/task paths remain supported.
See [onboarding](docs/onboarding.md), [the frozen specification](docs/workspace-onboarding-contract.md)
and the [pending root-owned live trial recipe](docs/workspace-onboarding-acceptance.md).
