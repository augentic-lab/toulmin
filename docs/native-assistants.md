# Native workspace and project assistants (GM3)

OE1 adds a guided entry: interactive `toulmin open PROJECT` offers existing conversations,
new agent/model and role selection, and reviewed project preferences. `agents.toml`
changes are applied at open/refresh after confirmation. Promoting or replacing a primary
uses a fresh conversation backed by an applied handoff; native history is retained.
The explicit commands below remain available. See [project agent entry](project-agent-entry.md).

A proposed co-worker role (an assistant that edits the primary's working tree, with its own
context and receipt) is designed in [native co-workers](native-coworkers.md) (CW1, design only).

Status: implemented after design/development authorization on 2026-11-25. This document
defines the L3 addition; PROGRESS.md records the actual verification and limits.

## Researcher workflow

Each workspace or project keeps its existing single primary binding. Named assistants have their
own persistent conversations, agent choice, context snapshots and read receipts.
Roles are independent of providers: Codex, Claude and Antigravity are all eligible.
GM3-W1 extends the same workflow to workspace scope (authorized 2026-12-03).

```sh
toulmin open PROJECT --agy
# Inside projects/PROJECT/ (or below):
toulmin open --agy
# Workspace assistant, including when invoked from a child directory:
toulmin open --workspace --agy
# Select a known workspace from anywhere:
toulmin open --in WORKSPACE --workspace --agy
```

`--agy` is the built-in shortcut for `--assistant gemini --agent antigravity --attach`.
It creates/reuses the assistant and preserves the primary. `--assistant LABEL` chooses
a different name; `--no-attach` overrides entry into the terminal. Conflicting agent
or Codex-write options are refused. If the name already belongs to another
provider, choose another name or explicitly replace it after archiving; it is never
silently changed. Project discovery/selection still applies; the shortcut does not
initialize a new workspace. The explicit commands remain available:

```sh
toulmin open PROJECT --assistant second-look --agent antigravity
toulmin aoe assistants PROJECT
toulmin aoe status PROJECT --assistant second-look
toulmin aoe refresh PROJECT --assistant second-look
# Workspace equivalents; --workspace keeps selection explicit:
toulmin aoe assistants --workspace
toulmin aoe status --workspace --assistant gemini
toulmin aoe refresh --workspace --assistant gemini
```

Opening the same name reuses that conversation; a different name creates a separate
one. It never replaces, archives or sends messages into the primary. `--new-session`
replaces only the selected archived assistant. Preferences and native setup/trust/
permission choices behave as for the primary. `--codex-sandbox` grants for primary
source sessions do not apply to assistants.

Workspace and project names are separate assistant namespaces. A workspace `gemini`
and a child project's `gemini` can coexist with different conversations, tokens and
drafts. `--workspace` overrides current-child-directory inference. Without explicit
scope, `open` retains its existing discovery/picker behavior. The shortcut never
initializes an empty directory or replaces a primary. Workspace assistants use the
explicit flags; the project agents.toml menu remains project-only.

Workspace primary contexts include guide.md with assistant discovery, the Gemini
entry and sharing/receipt boundaries. The same guidance reaches source-backed workspace
primaries. New workspace AGENTS.md also describes the workflow. Existing workspace
AGENTS.md is preserved; packaged guide changes mark the saved context stale so the next
explicit open/refresh delivers a new snapshot without recreating the conversation.
The primary can inspect saved helpers with `aoe assistants --workspace --offline`;
this does not launch a model or claim live readiness. Creating a helper does not send
a notice to the primary, and shared results still require explicit primary refresh.

New workspace conversations default to AoE group `research/WORKSPACE`, and project
conversations to `research/WORKSPACE/PROJECT`. `WORKSPACE` is the records root's directory
name, independent of the native code/drafts cwd. These are presentation labels; two roots
with the same directory name can use custom groups to distinguish themselves. Existing
primaries keep their current group when reopened; regrouping them is a separate metadata
operation through AoE's public group command.

OE2 creates assistants in the bound primary's current AoE group, including custom groups
or the ungrouped bucket, when both bindings use the same profile. An explicit assistant
open also aligns an existing assistant's group using AoE's public metadata command.
This preserves session ID, native conversation, cwd, context receipts and history; status
and the selection menu never regroup sessions. New assistants without a same-profile
primary group use the workspace/project default; reopening an existing assistant without
that primary preserves its current placement. Old CLIs without group metadata retain
compatibility.

AoE's repository-based views group by native repository, so independent assistant and
code directories can appear apart even when their explicit group matches. Use the TUI's
**Group by → Manual** (`g`, or `Ctrl+g` in strict hotkey mode), or the web sidebar's
**Groups** axis, to display the project's conversations together. Changing a presentation
mode does not require moving directories or rebuilding conversations. Open prints the
observed group and this hint for assistants. Native permission boundaries remain the same.

The researcher selected Manual grouping for the current workflow and deferred the OE3
upstream association proposal. Manual is a whole-view choice. Repository/organisation
views retain their existing placement rules; a later unmet need can reopen that proposal.
Group assignment alone does not grant access, share context or change native directories.

Assistants discuss, question and draft. The primary integrates their work and presents
proposals; the researcher still decides formal objects, stages, Briefs and handoffs.
An assistant does not become an independent reviewer merely because it is another
conversation: GM1's fresh isolated review contract remains separate.

## Updates and read receipts

An assistant reads a frozen context snapshot. Ordinary project updates, including the
primary appending notebook.md, are reported as `project updates available`; they do not
block delivery or acknowledgement of that already prepared, intact snapshot. `ack`
records the current token and its original fingerprint, without claiming newer inputs
were read. A repeated receipt remains idempotent while newer project data is available.
Workspace assistants use the same policy with `workspace updates available`.

Continue the current assistant task on its received inputs. Request an explicit refresh
when the task needs newer inputs; refresh/open can prepare a new snapshot and token, and
the old token then stops matching. New files are not automatically sent into a busy
conversation. Shared notes retain the fingerprint of the snapshot actually acknowledged.

Archive integrity, role/drafts identity, profile uniqueness and native conversation
identity remain strict. Damaged snapshots are errors, not ordinary update notices.
Current project validation and pending-publication guards also remain strict.
Primary-session freshness and source-pin receipt rules remain unchanged. Independent
reviews remain fresh isolated operations, and no read receipt approves research.

## Files and write boundary

An assistant starts in its own `projects/PROJECT/runs/assistants/NAME/drafts/`, or
`runs/assistants/NAME/drafts/` at workspace scope, with
generated role guidance. It does not start in the primary's code checkout or receive
an additional writable source/records directory. Its native permissions continue to
apply. Role guidance is not an OS sandbox and cannot constrain arbitrary external
commands; GM3 makes no hard filesystem-isolation claim. Parallel code implementation
continues to require distinct working checkouts and a separate engineering workflow.

The assistant reads the same current project state, charter, Brief, latest applied
handoff and source references. It has its own role guide and receipt command. Outputs
stay in its drafts directory. Draft changes alone do not refresh the primary or flood
its context. All formal paths and other sessions' drafts remain outside its role.

A workspace assistant receives workspace state, charter, confirmed overview/source
references where available, latest workspace handoff and same-scope shared notes.
Child summaries are available in the workspace card; child discussions, object bodies
and project assistant notes are not automatically copied. It discusses direction,
constraints, shared resources and questions across projects, using a workspace role
guide. It cannot apply proposals, create children or prepare a formal handoff in its
assistant role. Source and research-record write grants are not inherited from the primary.

To return a result, save a bounded UTF-8 Markdown draft and explicitly publish it:

```sh
toulmin aoe share PROJECT --assistant second-look \
  --input projects/PROJECT/runs/assistants/second-look/drafts/result.md
toulmin aoe refresh PROJECT
# Workspace sharing:
toulmin aoe share --workspace --assistant gemini \
  --input runs/assistants/gemini/drafts/result.md
toulmin aoe refresh --workspace
```

Share writes a create-only, digest-named note under that assistant's `shared/` directory,
with project/name, creation time, agent, AoE profile/session, observed native identity,
context token/fingerprint and input digest/path. It checks the selected live identity
and acknowledged context, does not run a model and never applies research objects.
It may preserve a result from an older acknowledged context; its provenance identifies
that context without claiming freshness or researcher acceptance.

The primary's next explicit open/refresh snapshots the latest published note per
assistant, checks its digest/scope, and labels it unconfirmed collaborative material.
Other assistants can read these notes too; an assistant excludes its own notes from
automatic resident input, avoiding self-triggered refresh. Older notes remain in files.
Nothing relays raw chat, auto-resends uncertain messages or silently merges conclusions.
Sharing is scope-local: workspace notes do not enter child contexts and project notes
do not enter workspace contexts automatically. Additional inputs remain explicit.

## Local identity and compatibility

Primary `.aoe/binding.json` remains unchanged. Assistant binding and launch identity
live in `projects/PROJECT/.aoe/assistants/NAME/`. Each has an immutable local identity
record pinning the role/name, records-root identity and native cwd identity; its binding
uses the existing L3 version 2 schema and project scope. Context archives live under
`projects/PROJECT/runs/assistants/NAME/` and carry the existing hashed manifest/receipt.
Receipt commands require `--assistant NAME`; tokens cannot acknowledge another binding.
Antigravity retains GM2's exact scoped launcher/UUID/generation semantics.

Workspace bindings/identity live in `.aoe/assistants/NAME/`; archives, drafts and notes
live in `runs/assistants/NAME/`. Binding/context/receipt version 2 already supports
`{kind: workspace}` and needs no change. Workspace launch identity and contribution
metadata use additive schema version 2 with `scope: {kind: workspace}`; project
identity/contributions retain schema version 1 and `project: NAME` unchanged. The
workspace draft seed and guide are separate from the existing project seed. No
migration is needed; old bindings, seeds, notes and archives remain valid. Older
clients do not discover workspace assistants and should not manage their lifecycle.

Assistant names use `[a-z][a-z0-9_-]{0,31}`. Paths, pins, input sizes and regular-file
types are validated before writes. Corruption and uncertain creation/delivery are
reported without repair or duplicate launch. One AoE session cannot be assigned to
multiple primaries/assistants, including across projects. Workspace removal discovers
assistant binding profiles and blocks/removes their sessions under existing rules.

New guidance, draft directories and published notes are regenerable or ordinary L3
research archives. Native bindings/launch identities remain ignored machine-local
state. Cloning retains shared notes but requires new local conversations. No L1/L2
schema, ruling, gate, Chief contract or dependency changes; no migration is needed.
Existing clients retain the primary and ignore auxiliary local bindings. Main context
archives retain their old schema with additional ordinary input snapshots.

## Changing the primary

The existing GM2 flow stays explicit: integrate desired assistant results, prepare a
handoff, have the researcher apply it, archive the primary, then open a fresh primary
with `--new-session --agent antigravity` (or another provider). The old conversations
and assistant remain available as history. There is no in-place role mutation or full
cross-provider chat migration; the new primary reads files and the applied handoff.

## Verification boundaries

Tests must cover primary preservation, multiple providers/names, scoped reuse and
receipts, source-backed primaries sharing no cwd with assistants, role guidance,
explicit result publication/freshness, archived replacement, uncertain outcomes,
corrupt/foreign pins and notes, path escapes, cross-profile removal and compatibility.
Provider-free AoE trials may use disposable fake natives; any live model tests must
use temporary workspaces, with technical evidence distinguished from acceptance.

Verified: 2,599 automated cases passed, including 50 assistant boundary cases; an
additional v3/v4 primary handoff/replacement check passed for both source formats.
A real-AoE/fake-native temporary trial passed parallel receipt/reuse, explicit sharing
and exact assistant restart while preserving the primary and source files. No actual
Codex/Claude/Gemini model or real-project usability trial was run for GM3.
