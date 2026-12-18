# Project agent selection through open (OE1)

The researcher requested interactive agent/model and primary/assistant selection on
2026-11-25, and confirmed that project configuration changes are reviewed/applied at
open/refresh rather than watched and applied in the background. This is an L3 addition.

Interactive project `open` shows existing conversations with their actual role, native
agent/model report and activity. Continuing one takes one selection. New conversations
ask for agent, native-default or explicit model ID, and role. When a primary exists,
the default role for a new conversation is assistant; selecting primary previews an
explicit replacement. Explicit native/assistant/shortcut flags and non-TTY calls retain
their direct behavior. `--agy` remains available.

OE2 keeps menu observation lightweight: read saved bindings and native facts without
repeating full research/source/context validation for every listed conversation. Selecting
or applying a choice still validates current data before changing files or attaching.
Attached opens prepare context, enter the native terminal promptly and deliver through
the bounded attached watcher once identity, readiness and freshness checks pass. Existing
submitted/uncertain contexts are not resent; detaching cancels pending delivery. Non-attached
open retains synchronous startup checks. This improves entry latency, not model inference.

Portable project intent lives in `projects/NAME/agents.toml`, separate from machine-local
AoE bindings and launch records. Configuration lists stable logical names, agent, optional
model, role and enabled flag. It has no native UUIDs, paths, credentials or running status.
At most one entry may request primary. Missing model means native default, not a guessed
available model. Actual model is still whatever the native CLI reports; a configured or
requested ID is never presented as an observed model. Model IDs are passed through typed
native CLI arguments, not AoE's structured-view-only model option.

```toml
schema_version = 1

[agents.main]
agent = "codex"
role = "primary"
enabled = true
# model omitted: native default

[agents.gemini]
agent = "antigravity"
role = "assistant"
enabled = true

[agents.impl]          # CW3: shares the primary's working tree
agent = "claude"
role = "coworker"
enabled = true
```

`role = "coworker"` needs a project working source; applying it from the menu still asks
for the typed co-worker name. A name keeps its role: changing an existing assistant to a
co-worker (or back) is refused; archive it and choose another name.

Open/refresh reads the file anew. A menu separates continuing the current session from
applying desired changes. Adding/editing configuration shows the proposed values and
requires terminal confirmation before saving. Invalid or concurrently edited files fail
without repair or lost updates. Configuration does not auto-start every enabled agent.
Before rewriting a valid file, the menu preserves its exact previous bytes, including
handwritten comments, under ignored `projects/NAME/.aoe/agent-config-history/`.
Disabling a conversation requires confirmation before its actual archive; changes that
cannot yet apply remain visible as pending intent.

Provider/model/role changes use fresh, explicitly chosen conversations. Existing native
chat is not migrated across providers or working directories. Primary replacement needs
an applied project handoff, an explicit acknowledgment of that handoff, and a quiet old
native session before archive. The archive is verified before creating the replacement.
Old history and context archives remain available. An assistant promoted to primary is
rebuilt from project files/handoff; its old helper conversation is retained separately.

Native setup, permission prompts and source-write choices remain operator-owned. Assistant
working directories and rights remain GM3's. Research objects, rulings, gates, independent
review isolation and Chief are unchanged. No L1/L2 schema migration. Existing project and
assistant bindings remain readable; absent project configuration is adopted only through
an explicit menu save. Runtime launch/model/profile provenance is ignored local L3 data.

Verification must distinguish config intent from live facts, exercise both CLI routes,
provider/model arguments, primary preservation, reviewed replacement/disable, concurrency,
failure/recovery, legacy/no-TTY compatibility and native permissions. Fake provider tests
are technical evidence, not real-model or researcher usability acceptance.
