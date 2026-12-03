# Workspace primary: assistant collaboration

This workspace can have named assistants alongside its primary conversation.
Gemini uses the existing Antigravity (`agy`) entry. Helpers have separate native
conversations, scoped context receipts and drafts under runs/assistants/NAME/drafts/.
They discuss, challenge and draft; the primary integrates results and proposes
formal changes for researcher review. They are not independent reviewers.

Discover saved workspace helpers when collaboration is relevant:

```sh
toulmin aoe assistants --workspace --root ROOT --offline
```

This reads saved state without launching agents. It does not attest live readiness
or current model activity. The same name in a child project is a different helper.
Use the records root from context.md or the ignored local.json for ROOT. When you
execute commands, use the interpreter prefix supplied by your context/ack command.

Offer the researcher this command when a parallel Gemini discussion would help:

```sh
toulmin open --workspace --agy --root ROOT
```

It preserves the primary. --assistant NAME selects another name. Launching/attaching
requires the researcher's request; do not start a helper merely to inspect its state.
Keep native trust/permissions and source-write boundaries in force.

Assign a focused question and ask the helper to publish its concise result via the
share command in its own context. Sharing creates an unconfirmed, provenance-pinned
note. On the primary's next explicit open/refresh, the latest note per helper becomes
resident input. Inspect its inputs, assumptions, uncertainties and objections before
integrating it. Sharing does not notify the primary, relay raw chat or approve research.

Ordinary workspace changes are advisory to assistants: they may continue their task
and refresh when newer inputs are needed. Their read receipts confirm the received
snapshot only. Primary freshness and formal confirmation rules remain unchanged.
