# Gemini native research sessions (GM2)

Antigravity CLI (`agy`) is an optional native research agent for both workspace and
project sessions. Install and sign in to agy first, and configure AoE normally.
This integration was exercised with AoE 1.22.0 and agy 1.5.16 on Linux; the launcher
uses POSIX locks/signals and Linux process identities. No additional Python dependency
or API key is required.

```sh
toulmin open --root /path/to/records --workspace --agent antigravity
toulmin open PROJECT --root /path/to/records --agent antigravity
toulmin aoe status PROJECT --root /path/to/records
toulmin aoe refresh PROJECT --root /path/to/records
```

The lower-level `toulmin aoe open` accepts the same agent. To make it the preference
for new sessions, set `agent = "antigravity"` under `[aoe]` in
`~/.config/toulmin/config.toml`. An existing binding keeps its own agent; archive
the old AoE session before an explicit `open --new-session --agent antigravity`.
To keep a project's primary live, use `open PROJECT --assistant NAME --agent antigravity`;
this creates a separate persistent collaborator. See [GM3 assistants](native-assistants.md).
Select the Gemini model in agy's own interface/configuration. Native settings are
separate from `tools/models.toml`, which configures independent review rounds.

Login, first-run terms/theme choices, folder trust, updates and tool permissions
remain operator-owned. If one blocks startup, enter that AoE session, resolve it,
then run the displayed refresh command. Toulmin never selects a native permission
option or clears occupied input. This is a normal collaborative session using
your native configuration, unlike GM1's fresh isolated, tool-denied reviews.

## Identity, readiness and receipts

AoE launches agy but does not currently discover or verify its native resume target.
Toulmin therefore supplies a unique launcher through AoE's public `--cmd-override`.
It installs a **per-session** documented `statusLine` command stacked below agy's
built-in line; it does not edit global settings or install hooks. A custom user
status-line command is replaced in this managed session. Keep the Toulmin line
enabled: missing status receipts stop automatic delivery and acknowledgment.

The native callback reports the actual conversation UUID, cwd, selected model,
activity and usage. Toulmin binds it to the exact public AoE command, session ID,
profile, research scope and launch process generation. Shared “last conversation”
files, title guesses and recent-history scans are never identity sources. Manually
launched unmanaged agy sessions cannot be adopted with `aoe bind`; create a managed
session through `open` instead. Concurrent processes cannot use one launcher.

Before delivery, both AoE's live idle/empty-composer check and a fresh native idle
report must pass. Toulmin requests that report by redrawing the exact native process
with SIGWINCH, without typing anything. Queued input, pending permissions and background
tasks prevent delivery. Plain `status` only reads metadata; it does not redraw or write.
Uncertain send outcomes retain the existing explicit inspection/resend boundary.

Before the first model turn agy reports an empty UUID. A local create-only context
pin connects that initial context to the first UUID of the same unique launch
generation, avoiding a second delivery when the UUID appears. Existing immutable
context manifests/receipts may retain `provider_session_id: null`; they are not
rewritten. Changing conversation with `/new` invalidates the old context and receipt.
A receipt confirms the agent reports reading the files, not comprehension or approval.

## Recovery, reporting and compatibility

AoE still owns start/stop/archive/attach. On an AoE restart, the scoped launcher uses
`agy --conversation EXACT_UUID` only for its own recorded conversation. The first
reported UUID must match that target. A new session never follows another scope's
most recent conversation, even when they share a cwd. An initial unidentified context
cannot survive a process-generation change; refresh prepares a new one conservatively.
With a known context UUID, exact-conversation reuse remains possible across restarts.

Handoff drafting, researcher-confirmed application and file-based rebuilding use the
existing workspace/project protocols. Archive an unavailable session and explicitly
open a new one to rebuild from current files and the latest applied handoff. No native
history or handoff becomes a complete transcript. Research permissions, proposals,
formal object application, gates, independent reviews and Chief are unchanged.

The model line identifies what the native CLI reports, including its effort if given;
it does not attest remote model weights. Usage shows native total input/output and
available current-context counts. Cumulative cached tokens are **not reported**, rather
than assumed zero. No price is estimated. Before a response, usage may be unavailable.

Operational files live under each scope's ignored `.aoe/antigravity/<nonce>/`: immutable
configuration/owner/context pins, mutable sanitized runtime metadata, prior-generation
history and lock files. Email, quota and conversation content are excluded. These are
machine-local L3 records, not synced research state. Missing/corrupt metadata fails
closed; do not manually copy bindings to adopt another machine's process. Existing
binding versions 1–4 and context formats remain unchanged, with `antigravity` added
as an optional L3 agent value. No L1/L2 migration is needed. Older installations that
do not recognize that value refuse it; Codex/Claude bindings retain their behavior.

Technical verification uses fake providers and disposable live workspaces only.
It establishes entry/receipt/recovery behavior, not research quality or real-project
usability acceptance. See [GM1](gemini-review.md) for independent review isolation.

Primary interfaces checked on 2026-11-24:

- [agy status-line fields and settings](https://antigravity.google/docs/cli/statusline?authuser=1)
- [agy conversation management](https://antigravity.google/docs/cli/conversations/)
- [AoE native resume limitations](https://www.agent-of-empires.com/guides/session-resume/)
