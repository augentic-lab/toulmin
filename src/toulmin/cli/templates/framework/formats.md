# L1 file contract v1

Status: skeleton contract frozen in T1, following TODO.md Q1–Q9 recommendations and the user's authorization to continue.
This document defines the v1 format. T1 implements IDs, references and session read order; T3 implements file encoding/decoding, object fields and direct-reference validation.
English machine fields are authoritative. Neither Python classes nor the CLI may redefine their meaning.

## Files and identifiers

- Use UTF-8 and LF. The first line of an object file must be `---`; the next standalone `---` line ends the YAML header. All remaining bytes form the Markdown body, which must not be rearranged when read or written back.
- The YAML header is a mapping accepting only strings, booleans, integers, finite floats, null, lists and string-keyed mappings. Reject duplicate keys, explicit tags, anchors/aliases, merge keys and multi-document headers. Never construct Python objects.
- Every object requires integer `schema_version: 1`; booleans do not count as integers. Reject unknown versions without automatic migration. Reject unknown fields; custom data belongs only in optional `extensions` mappings with `namespace.name` keys.
- Date/time fields are quoted RFC 3339 strings with time zones; generated values use UTC `Z`. Do not rely on YAML date conversion. Example: `"2026-10-31T10:00:00Z"`.
  Since U3, generated object timestamps use second precision and generated headers list fields in this contract's order without line folding. Handoff draft/record timestamps keep sub-second precision because drafts are identified by content digest. Readers accept fractional seconds and any key order, so older files need no migration.
- Project names consist of lowercase ASCII letter/digit segments separated by single hyphens, such as `tail-latency`. Slashes, dots, spaces and empty segments are forbidden.
- Number each of the seven object types within its project, starting at 1 with at least three digits: `C-001`, `C-999`, `C-1000`. Reject aliases such as `C-1`, `C-000` and `C-0001`.
- Filenames must be the ID plus `.md` in the corresponding type directory. Deletion is not a normal operation: retain old objects and do not recycle used IDs. Concurrent creation must allocate exclusively or fail with an explicit conflict.
- References use `C-001` or `other-project/C-001`. Resolve the former within the current project and the latter within the same workbench root. Absolute paths, `..` and symlink escapes are forbidden.
- Machine-recorded file paths are relative to the workbench root and use `/` separators. External sources use separate URL fields, never local-path fields.
- Do not maintain a duplicate ID index in object files. Repository validation checks reference existence/type and source-file existence; string parsing alone does not.

| kind (new argument) | Prefix / directory | Initial status | Readable statuses |
| --- | --- | --- | --- |
| claim | C / claims | proposed | proposed, challenged, supported, accepted, refuted, superseded |
| evidence | E / evidence | valid | valid, invalidated |
| objection | O / objections | open | open, answered, accepted, deferred |
| decision | D / decisions | active | active, superseded |
| exploration | X / explorations | pending | pending, adopted, dropped |
| spec | S / specs | todo | todo, in-progress, awaiting-acceptance, passed, failed |
| run | R / runs | Explicit completed or failed | completed, failed |

The ID prefix and directory determine the object type; do not add a metadata `kind`. Evidence's `kind` field refers specifically to the evidence category.
Archive Runs after the manual model session ends; never invent running/completed outcomes. Raw output goes in `runs/YYYYMMDDTHHMMSSZ-name/` (valid UTC timestamp, ASCII alphanumeric/underscore/hyphen name); Run metadata goes in `runs/R-001.md`.
Drafts use only Run-local labels and receive object IDs upon confirmed intake into formal directories.

Regular non-Markdown files directly under `runs/` (for example `current-*.txt`, JSON,
CSV or log files) are opaque raw artifacts, not malformed Run objects. They are not
parsed, allocated IDs, or automatically included in resident context/fingerprints.
Keep full raw outputs in archive subdirectories as above. Top-level `.md` files remain
strict formal objects, except the separately defined `notebook.md` working log. Symlinks
and special files remain invalid, as do stray files in the other formal object directories.
OE1-F1 compatibility: this additive discovery allowance changes no v1 object fields,
references or Run output rules. Existing bytes are preserved; no data migration is needed.
Older clients can still reject flat raw files; update the client rather than rewriting
research materials. Formal-object validation is unchanged.

## Common fields and provenance

Every object requires `schema_version`, `id`, `status`, `created`, `source` and `confirmed_by`.
All non-Run objects may have `decisions` (a list of Decision references, empty by default). All objects may have `extensions`.

`source` must be exactly one of the following forms, without mixed or missing fields:

- Human-authored/human-archived: `{kind: human, actor: "Tianchi YU"}`; actor is a nonempty attribution.
- Derived from a model Run: `{kind: run, ref: R-001, path: "projects/demo/runs/20261031T100000Z-review/output.md"}`.
  ref must identify a Run; path must exist under that Run.output. Trace model, role and session through the Run rather than duplicating fields that could drift.

`confirmed_by` is `{actor: "Tianchi YU", at: "2026-10-31T11:00:00Z"}`, recording human confirmation of intake, not authentication.
Runs themselves are archived by a human, so their source must be human and cannot self-reference. Run metadata records model, role and session_id.
All strings must be nonempty after trimming, except explicitly permitted empty sections and null fields. Validate each list element against its specified type.

## Type-specific fields and body

Use the unique level-two headings specified below. Required sections must contain nonempty content; section names are case-sensitive and must not repeat.
Store Claim statements, Objection content and similar body content only once, never again in metadata. The program does not infer that a conclusion is established from free text.

| Type | Additional required metadata | Optional or conditional fields | Required body sections |
| --- | --- | --- | --- |
| Claim | `type`, `importance` | `tags: list[str]`, empty by default; `validation_plan: str`; `superseded_by: Claim reference` required when superseded; `decisions` | `Statement` |
| Evidence | `target: Claim reference`, `direction`, `kind`, `grade`, `provenance` | `verification` required when grade=verified | `Material`; also `Invalidation` when invalidated |
| Objection | `target: Claim reference`, `severity` | `decisions` | `Content`; retain `Response` and `Ruling`, initially allowed to be empty |
| Decision | Nonempty `related: list[object reference]` | `superseded_by: Decision reference` required when superseded | `Context`, `Choice`, `Rejected alternatives`, `Rationale` |
| Exploration | `lens: str` | `adopted_as: Claim reference` required when adopted | `Content`; also `Rationale` when dropped |
| Spec | `target: Claim reference` | `evidence: list[Evidence reference]`, empty by default, nonempty when passed | `Requirements`, `Acceptance criteria` |
| Run | `model: str`, `role: str`, `input_files: list[str]`, `output: str`, `session_id: str or null`, `duration_seconds: nonnegative number or null` | input_files may be empty; use null for unknown session/duration, never guesses | `Summary`; also `Failure` when failed |

Enums and nested fields:

- Claim.type: problem, magnitude, mechanism, novelty, assumption, deployability. Use tags for workload/hardware rather than adding types.
- Claim.importance: core, secondary. Represent G2's pending validation with a nonempty `validation_plan`, not a new pending Claim.status.
- Evidence.direction: supports, refutes; kind: measurement, literature, derivation, experiment, computation; grade: verified, model-asserted, intuition.
- Objection.severity: fatal, major, minor.
- Evidence.provenance: a nonempty list of records, each with a nonempty `description` and exactly one of `path` or `url`. Paths must exist. URLs must use http/https; the skeleton does not verify their content over the network.
- Evidence.verification: `{method: str, result: str, artifacts: list[str]}`; artifacts must be nonempty and files must exist. Structural completeness proves only that a verification record was supplied, not that the scientific conclusion is correct. The researcher still confirms the evidence grade.

Conditional rules: answered Objections require a nonempty Response; accepted/deferred require a nonempty Ruling, and accepted also requires a Decision reference.
Accepted/refuted/superseded Claims must reference at least one Decision; a refutation decision should explain the refuting evidence or accepted objection.
R1 (additive within v1): a Claim whose wording is revised becomes `superseded`, and `superseded_by` names the successor Claim in the same project. The field is forbidden for other statuses and cannot name the Claim itself. The successor carries no back-reference, and revision chains must not loop. Objections, Evidence and Specs keep their original targets; nothing is retargeted. Older toolkit builds reject the new status, but no existing file changes meaning, so no migration is needed.
Superseded Decisions retain their old body. Never automatically delete invalidated evidence or rejected explorations.

## PROJECT.md and brief

PROJECT's YAML header requires `schema_version: 1`, `project`, `stage`, `recent_decisions: list[Decision reference]`, `next_step: str` and `last_handoff: str or null`.
Stage values: explore, critique, brief-final, build, accept, done. Template defaults: explore, recent_decisions=[], last_handoff=null.
The body requires `Goal` and `Constraints`. Keep the file within 40 lines; report excess length rather than truncating handwritten content.
`last_handoff` is a filename under sessions, pointing only to a confirmed applied handoff, never a draft. Retain an abandoned project's stage and record the reason in a Decision; do not invent an abandoned stage.

Write the brief by hand, with Problem, Why now, Magnitude, Closest prior work, Objections and responses, Kill criteria and Minimal validation experiment sections.
Explicit object references use `[[C-001]]` or `[[other-project/E-001]]`. Check only these markers' syntax and object existence; markers in code blocks are not references.
Other Markdown links and natural language fall outside the skeleton's consistency checks.

## Handoff drafts and applied records

Drafts are not an eighth research object type. Save them in separate archive directories under runs, with schema_version, project, session_id (null if unknown), created,
`base_project_sha256`, `recent_decisions` and `next_step`. Body sections: Done, Decisions, Open questions, Next step.
recent_decisions may reference only existing researcher decisions; an empty list means no new decisions are included. next_step is the sole next-step text applied to PROJECT; the body Next step points to that field to avoid duplicate facts.
Draft directories use runs/YYYYMMDDTHHMMSSZ-handoff-<random-value>/, with filename draft.md.
Applied records retain every draft field and the body, adding source_draft (root-relative path), source_sha256, applied_by, applied_at, project_sha256 and previous_handoff (previous handoff filename, null for the first).
source_sha256 hashes the original draft's complete bytes. project_sha256 hashes PROJECT at application time for historical traceability; later manual edits need not match it.
After application, PROJECT.last_handoff points to sessions/YYYYMMDDTHHMMSSZ-<full-draft-SHA256>.md; the UTC time is the first confirmed application time.
Identify repeated application by the full content digest. Even when a later handoff exists, never rewrite the old record or revert PROJECT.
Replay must also find the record through PROJECT.last_handoff/previous_handoff. An orphan session does not prove both public files were updated; without a recovery intent, preserve the files and report an error.
T5 replaces the previously planned random session suffix with a content digest to locate applied records without an index. No existing formal handoff data needs migration; object v1 fields/version are unchanged.

Input summaries permit only optional session_id, recent_decisions and next_step metadata; the body requires Done, Decisions and Open questions.
The command adds the sole Next step section with fixed text `See metadata next_step.`. Without input, the first three sections explicitly record unknown information, session_id=null,
recent_decisions=[], and next_step inherits the current PROJECT value. This does not assert that the session actually made no decisions.

## Handoff recovery records (internal files)

Before application, save complete before.md, after.md, session.md, draft.md and intent.md under the project's .handoff-pending/.
The intent header contains schema_version, project, session_filename and the four images' <name>_sha256 values. These are recovery records, not an eighth research object type.
Write and fsync each complete file before publishing the journal, then publish the session and atomically replace PROJECT. Only recent_decisions, next_step and last_handoff may change; the body and other fields must match.
Recovery checks checksums and current PROJECT bytes, accepting only the exact before or after image. Otherwise preserve every recovery record and report a conflict.
After both public files are complete, atomically rename the journal to retire it before cleanup, so interrupted cleanup cannot leave a partial pending journal. The research workbench .gitignore excludes journals.
POSIX flock coordinates handoff writers using a lock file in the system temporary directory. Process death releases the lock automatically; retain the file to avoid inode races.
POSIX file/directory synchronization is a local implementation requirement of L1 file storage. Models and protocols depend on no specific CLI.

## Review draft blocks and intake records (C1)

A reviewer's raw output stays opaque prose except for its last top-level fenced code block whose info string is `yaml` or `yml`. That block holds a nonempty list of draft mappings parsed with the same restricted YAML subset as headers:
`label` (ASCII letters, digits, `_` or `-`, unique in the block), `target` (one Claim reference), `severity` (fatal/major/minor), `content` and `grounds` (nonempty strings), and optional `uncertainty`. Unknown fields, level-two Markdown headings in the text, and an unparseable block are errors with file and line.
Output without such a block is still archived as a Run; its drafts are taken in by hand with draft/new as before.

`intake.md` beside the raw output records the researcher's choices. It is not an eighth object type. Header: `schema_version: 1`, `run` (the local Run whose output is this archive directory), `output` (root-relative raw output path in the same directory) and `outcomes`, a list of
`{label, outcome, by, at}` plus `object` or `reason`: `taken` and `partly` require `object` (an Objection whose source cites this Run and output); `rejected` requires `reason` and forbids `object`. Labels appear at most once and must exist in the raw output. Entries are appended, never changed or removed.
Since C5-F2, `duplicate` requires `object`: an existing, unqualified Objection ID in this
project, of any status and with any original source/Claim target (including a superseded
Claim). It creates nothing. Its optional `reason` is nonempty text when supplied; `by`
and timezone-bearing `at` record the researcher's choice as for every other outcome.
An Objection taken in from a draft has source `{kind: run, ref, path}`, the draft's target and severity (a researcher override is recorded as `partly`), status open, and the body `## Content` (content, then `Grounds:` and `Uncertainty:` paragraphs), empty `## Response` and `## Ruling`.
Compatibility: C5-F2 is additive within schema_version 1. Existing records stay valid;
object fields are unchanged and no migration is needed. A build older than C5-F2 refuses
an intake record containing `duplicate`. Existing rejections are never reclassified by prose.

An intake recommendation (`intake-<UTC>[-name].md` under runs/proposals/) has
`schema_version: 1`, `kind: intake-recommendation`, root-relative raw `output` and
`recommendations`: one mapping per pending draft, with `label`, `outcome`
(`take`, `partly`, `reject`, `duplicate`) and `reason` (the agent's grounds). Only `take`
may set `severity`. `partly` requires `object`, the hand-written Objection from this
output; `duplicate` requires `object`, an existing local Objection ID it repeats.
Other outcomes forbid `object`. The duplicate recommendation adds no object or status
change. Its reason may be retained with the researcher's duplicate intake choice.
Older recommendations remain valid; older builds refuse the new duplicate outcome.

## Role input manifests (C2)

A role file `roles/<role>.md` used by an independent session starts with a YAML header (same restricted subset) that lists exactly the files the session receives. It is a template contract, not a research object.
Header: `schema_version: 1`, `role` (the filename stem: lowercase letters, digits and hyphens), `operation` (`critique` or `synthesize`) and `inputs`, a nonempty list of unique root-relative patterns that must include `roles/<role>.md`.
`{project}` is the only placeholder. `*`, `?` and `[...]` may appear in the last path component only. Every pattern must stay inside this allowlist: `AGENTS.md`, `roles/*.md`, `framework/*.md`, `global/papers/*`, `global/assumptions/*`, `projects/{project}/brief.md`, `projects/{project}/claims/*.md`.
A pattern may narrow an allowlisted wildcard while keeping its suffix (for example `claims/C-00?.md`). Sessions, handoffs, Runs, Decisions, Objections, PROJECT.md, calibration reports and other projects therefore cannot be named.
Roles without a header (for example the scribe) have no manifest and are not independent sessions.
Compatibility: additive. Object formats are unchanged; no migration.

Automated review archives (C3): `toulmin review` writes `runs/<UTC>-review-<persona>-<model>/` with `prompt.md` (the exact prompt, every input file inlined between `<<<FILE path>>>` and `<<<END FILE path>>>` markers), `output.md` (the raw final answer, when there is one) and, for a failed session, `tool.log` (exit status, stderr and stdout, truncated).
R6 (additive archive file, not an object): when the tool reported token usage, the archive also holds `usage.json`: `schema_version: 1`, `tool`, `input_tokens` (all input, cached included), `cached_input_tokens`, `output_tokens`, `reasoning_output_tokens` (each a nonnegative integer or null when not reported), `cost_usd` (number or null) and `reported` (the tool's own usage record, verbatim). Counts are never estimated; a session that reported nothing has no file. Run fields are unchanged and older archives without the file stay valid, so no migration is needed.
Its Run is an ordinary v1 Run: source `{kind: human, actor}` (the operator who started the round), `model` as configured or as reported by the tool (otherwise `<adapter> default (not reported)`), `role` = persona, `input_files` from the manifest, `session_id` as reported or null, `duration_seconds` measured. A failed Run states the reason under `## Failure`.
`tools/models.toml` (workbench configuration, not research state) holds `[review]` max_runs, parallel, timeout_seconds and default personas/models, and `[models.<name>]` adapter (`claude-code` or `codex`), model, optional command, extra_args and env (variables added to the session environment, `~` expanded; e.g. a review-only `CODEX_HOME`). Model names are plain strings.

Cross-validation answers and syntheses (C4) are archived like reviews: `runs/<UTC>-crossval-<model>/` (Run role `crossval`) and `runs/<UTC>-synthesis-<model>/` (Run role `synthesizer`; the archive name carries the local model name that rotation reads).
An answer ends with a final fenced yaml list of points: `label` (unique), `position`, `grounds`, optional `uncertainty` and optional `target` (a Claim in this project).
A synthesis ends with a final fenced yaml list of groups: `group` (unique label), `kind` (`disagreement`, `agreement` or `singleton`), `drafts` (items cited as `R-NNN/label`), `note` and optional `target`. Every item of the round appears in exactly one group; a singleton cites one item; agreements and disagreements cite items from at least two Runs.
These blocks are commentary on archived outputs: they never become objects, and intake refuses synthesizer and crossval outputs. Additive; object formats unchanged; no migration.

## Errors and compatibility

Syntax/field errors must include the file path and field name, with a line number when available. Never skip corrupt files and then declare the entire project valid.
Reading permits all valid stored statuses; new creates only initial statuses (Runs must explicitly state their outcome). The researcher rules on status changes and records a Decision.
Do not import old drafts lacking schema_version. This repository has no persisted v0 research objects, so no data migration script is needed for this revision. Future version changes require an impact assessment and migration scripts for existing data.

T3 implementation notes: new takes a draft inside the workbench, containing source, type-specific fields and body, without id, created or confirmed_by.
schema_version may be omitted or set to 1; status may be omitted except for Run outcomes. new permits only initial statuses.
Intake assigns an ID and UTC creation time and records the confirmer without changing the original draft. Explicit --confirm and --confirmed-by record an authorization declaration, not authentication.
A project-level temporary directory lock coordinates creation. Fail explicitly if it exists; do not delete another session's lock. After fsync, publish the complete file through an exclusive hard link, never overwriting existing objects.
new validates the candidate's direct references and Run source, without recursively traversing a potentially cyclic network. Whole-project diagnostics belong to T4. Submitting the same draft again allocates a new ID without overwriting prior records.
This clarification covers only the draft interface and archive naming, without changing existing object fields/version. No actual research data in the repository needs migration.

See [format-examples.md](format-examples.md) for seven valid examples and an invalid variant of each.

## UI1 project setup archive

The optional TUI records researcher-supplied setup input under `projects/<project>/runs/setup/`.
This auxiliary archive is not a research object and does not change object schema_version 1.
`intent.md` has a restricted YAML header with required `schema_version: 1`, `project`, timezone-aware `created`, nonempty
`goal` and `motivation`, `source_name`, `source_file`, `source_sha256`, and SHA-256 fields
`project-before_sha256`, `project-after_sha256`, `brief-before_sha256`, `brief-after_sha256`.
Source fields are all null without import; otherwise source_file is `source.md` or `source.txt`,
source_name is the original filename and source_sha256 hashes the original UTF-8 file bytes.
The four image files use those names with `.md` extensions. Validation reconstructs expected
after-images from the supplied values and verifies every checksum before recovery.
`scaffold-ready` contains `1` followed by LF; `complete` contains the intent byte digest followed
by LF. Complete setup input is published before scaffolding or target replacement. Recovery
accepts only exact before/after target bytes and refuses externally edited targets.
Goal content must fit PROJECT's existing 40-line limit. Motivation is quoted in the initial
brief so imported Markdown headings cannot change its section structure; raw source is retained.
Existing objects and workbenches require no migration. Older commands ignore the setup archive
as raw material in a runs subdirectory. This is a UI1 storage addition; conversation and report
proposal formats are defined below.

## UI2 discussion and Brief proposal archives

This additive auxiliary format leaves the seven object schemas and existing projects
unchanged. No migration is required. Opening older projects creates no records. All
metadata documents use the restricted YAML front matter and integer `schema_version: 1`;
unknown fields/versions are errors. Paths go through the existing repository path checks.

One conversation lives at `projects/<project>/runs/conversations/main/`. Each request
is a directory `<UTCstamp>-<32hex>` with a time-ordered unique suffix. A complete staged
directory is published before invoking a tool. Unpublished `.new-*` preparation directories
are not turns; opening them does not authorize cleanup or a retry.

| File | Metadata / content |
| --- | --- |
| `task.md` | `id`, `operation` (`explore`/`brief`), configured `model` alias, requesting `actor`, `created`, direct Run `archive`, `status` (`running`/`completed`/`failed`), nullable `run`, `inputs`, `prompt_sha256`, `context_sha256`, `user_sha256` |
| `input-N.md` | Exact input snapshots; each `inputs` entry has `source`, `snapshot`, `sha256`. Ordered sources: AGENTS, PROJECT, saved Brief, then the optional handoff named by the frozen PROJECT. |
| `user.md`, `context.md`, `prompt.md` | Exact submitted message, base context and full request prompt; hashes checked on read. |
| `before.md` | Exact saved Brief used for this request; identical to its Brief snapshot. |
| `outcome.md` | `model` reported by the tool, nullable `session_id`, nullable `duration_seconds`, nullable `failure`, `log`, `text`; empty Markdown body. Escaped YAML text retains tool line endings. |
| `proposal.md` | Brief operations only: `id`, source `run`, `status` (`pending`/`applied`/`dismissed`), `before_sha256`, nullable confirming `actor`/`at`, original `text`; empty body. |
| `draft.md` | Optional researcher-edited proposal text; does not replace the saved Brief. |
| `application.md` | Confirmed intent: `id`, `run`, `actor`, `at`, `before_sha256`, `after_sha256`, `status` (`applying`/`applied`); exact confirmed after text as the Markdown body. |
| `after.md` | Retained exact confirmed after image. |
| `recovery.md` | Explicit orphan recovery: `actor`, `at`; explanation in the body. |

The normal Run uses the existing direct `runs/<UTCstamp>-discussion-<suffix>/` archive
contract. That archive holds the initial `task.md`, exact `prompt.md`, `outcome.md`, raw
`output.md` and `tool.log`. Run `input_files` reference the frozen snapshots plus the
context/user/prompt, and `role` is `explorer` or `brief-author`. Formal Run status remains
completed/failed; cancellation/interruption is failed with a Failure section. Task/model
aliases and reported model names are provenance strings, not vendor enums.

Outcome publication precedes Run creation. Finalization finds an existing Run by its
archive before allocating an ID, so explicit recovery never duplicates the model call
or its Run. Terminal task publication follows the Run and any proposal. A saved outcome
can therefore be finalized after interruption without invoking a model again.

Applying a proposal validates nonempty UTF-8/LF text and existing Brief reference rules,
then compares the current Brief against the frozen before image. It records the confirmed
intent before replacing the Brief and retains both images. Recovery accepts only that
intent's actor/text and a current file matching before or after; conflicting external
edits are preserved. Completed replay never reapplies an old Brief over a newer one.
These files are not an additional database or a second hand-maintained object index.

### Exploration workspace addition

An exploration request may additionally contain `research/` with downloaded or derived
materials, `tool-events.jsonl` with complete CLI stdout, `tool-stderr.log` with stderr,
and a CLI final-message file. The host writes tool logs outside the model's writable
research directory. Research materials are untrusted auxiliary files, not formal Evidence.
The exact prompt names the current writable workspace and existing earlier workspace
paths; naming a path does not freeze its contents. Citation statements remain model-reported.
Older requests without these optional files load unchanged; no schema migration is needed.
The existing frozen input snapshots and hashes still refer to supplied context only.

### Native exploration continuation addition

New persistent exploration requests add optional `continuation_sha256` to `task.md` and
a version-1 `continuation.md` record with exactly these fields: `configuration` (opaque
SHA256 fingerprint), `mode` (`fresh`/`resume`), `reason`, `anchor` (workspace request ID),
nullable `previous` (most recent earlier exploration request ID), and nullable `session_id`
(the native ID requested for resume). The body is empty. The marker requires the exact
manifest bytes; missing/changed manifests fail validation instead of becoming stateless
requests. Unmarked manifests are rejected. Existing requests without either file/field
remain valid and cause a fresh file-based start on their next exploration request.

Reasons are `first-turn`, `explicit-fresh`, `legacy-session`, `configuration-changed`,
`previous-failed`, `previous-no-session`, `previous-recovered` and `resume`. References
must match the ordered prior exploration and its successful outcome. A resume inherits
that request's anchor; a fresh request anchors itself. The actual returned native ID is
stored in the existing outcome/Run field. The continuation record is also copied into
the normal Run archive and listed in Run inputs. No seven-object schema changes or
migration scripts are required; this is an additive auxiliary format change.
Older TUI releases reject the new request marker as an unknown field; upgrade the reader
before opening native-continuation requests. Existing records are not rewritten on open.

Resumed requests reuse `anchor/research/` as their writable workspace. Exact prompts,
tool traces, host-written final-message files, outcomes and Runs stay in each individual
request/archive. The provider's native session cache is auxiliary runtime state outside
the workbench, not a replacement for these portable files.

## Native interactive session records (UI-N1, auxiliary version 1)

`projects/PROJECT/runs/native/SESSION_ID/` uses IDs `YYYYMMDDTHHMMSSZ-<32 lowercase hex>`.
`session.md` freezes schema_version=1, id, agent, actor, created, status (started/closed),
run (null/Run ID), archive, inputs (source/snapshot/sha256), and context_sha256. Inputs are
AGENTS, PROJECT, Brief and any last handoff in `input-N.md`; `context.md` and `before.md`
are immutable. The `research/` subdirectory contains a mutable context copy and native
materials including optional `draft.md`; its files are not verified Evidence.

Closure writes `close.md` before publishing a Run: schema_version, closed, exit_code,
interrupted, nullable model/session_id, nullable exact UTF-8 draft plus draft_sha256, and
nullable base64 diagnostic plus diagnostic_sha256. `frozen-draft.md` and
`frozen-diagnostic.log` preserve output; the ordinary Run points to
`runs/TIMESTAMP-native-UUID/` with context.md, close.md and optional draft.md and
terminal-diagnostic.log. These files are not a complete conversation transcript.

`application.md` records schema_version, id, run, actor, at, status (applying/applied),
before_sha256, after_sha256 and exact text, with immutable `after.md`. Apply requires
a successful closed Run, valid draft, exact preview and matching current Brief.
Per source/draft/context limit is 1,000,000 bytes; diagnostics 8,000,000 bytes; encoded
records 24,000,000 bytes. Nothing is silently truncated. CRLF output is archived exactly
but cannot be applied as a Brief. Links, nonregular files and invalid UTF-8 are refused.

This is additive auxiliary storage; seven-object schemas are unchanged. Existing data
needs no migration. Older readers understand the normal Runs but not native session controls.


## R8 B2 — Build requests and frozen contracts (additive)

`projects/NAME/runs/proposals/build-YYYYMMDDTHHMMSSZ[-name].md` is a proposal,
not a formal object. `toulmin draft build NAME --spec S-NNN [--repo PATH]` writes its
prefilled skeleton under runs/drafts/; the agent fills it and moves it unchanged in name
to runs/proposals/ for the researcher.

```yaml
---
schema_version: 1
kind: build-request
spec: S-001
repo: /absolute/path/to/code-repository
base_branch: main                       # optional existing commit/branch
task_id: example-s001                  # optional; default NAME-s001
tool: codex
trust: false                           # optional; confirm worker folder trust only
command: claude-mix                    # optional; worker launcher on PATH
checks: ["python3 check.py"]
protected: [tests]                      # optional; omission means no protected paths
test_first: true
budget: {rounds: 15, hours: 4}
---
## Why
The Spec is ready to build.

## Context for the implementer
Optional implementation context.
```

The fields above are exhaustive. `spec` is a local Spec ID. `repo` is an absolute path to
an existing git work tree. `task_id` is 1–128 ASCII letters, digits, underscores, dots or
hyphens, starting with a letter or digit. `tool` is a string; the Chief adapter checks its
supported launchers (codex, claude, antigravity), keeping vendor control out of L1.
`checks` is a nonempty list of nonempty strings without `<fill:` markers; `protected` is
a list of repository-relative paths without traversal. `test_first` and optional `trust`
are Booleans. `trust` defaults to false; the draft prefills it from
the merged workspace Chief configuration (`chief.local.toml` overrides `chief.toml`). When true,
apply adds `--trust` to Chief's CLI invocation, confirming
only the worker's folder-trust prompt, never file edits or commands. It is not a contract JSON
field. The preview shows this choice explicitly. `budget`
has positive integer `rounds` and positive finite numeric `hours`. `Why` is required and
shown only to the researcher; the optional Context section is included in the contract.
Optional `command` (2026-11-13, additive within v1) names the program Chief launches the
worker through instead of its configured default for `tool`, for example a wrapper that
routes Claude Code to another provider's model. It is a bare program name on the worker's
PATH: 1–128 ASCII letters, digits, `_ . + -`, not starting with `.`, `+` or `-`, with no
spaces, paths or arguments (Chief's own rule). It is copied into the contract as `command`
only when set, so contracts of requests without it are byte-identical to before. Older
toolkit builds refuse a request that contains it ("unknown field"); existing requests and
frozen contracts need no migration.
Unfilled placeholders anywhere in a proposal prevent application.

On apply, `projects/NAME/runs/<UTC>-build-S-NNN/` contains:

- `contract.json`: the frozen Chief JSON contract, with repo, name, goal, checks, protected,
  test_first, tool, budget and optional base_branch and command. The goal includes the Spec's Requirements
  and Acceptance criteria verbatim, its target Claim's current successor Statement (if revised),
  titled `Target Claim C-001 (current: C-002): Statement`, PROJECT.md Constraints,
  optional request Context, and the fixed instruction to preserve criteria/checks and deliver
  on chief/<task_id>. No handoff, discussion, Brief or unrelated object text is included.
  The name is `NAME S-NNN: <summary>`: the first Requirements sentence, whitespace-collapsed
  and capped at 60 characters including “…”, cut at a word boundary when one exists.
  The full text stays in goal.
  Interrupted applies retain a matching legacy frozen title rather than renaming the task.
- `request.json`: recovery provenance: proposal path and sha256, task ID, Chief home,
  command and optional `host` (starting machine's socket.gethostname(), added in S3 by L3).
  It binds this archive to this request, without a separate index. Host is never sent in
  the Chief contract. Old records without host remain valid; a recorded different host
  refuses interrupted recovery and directs the researcher to continue on that host.
- `chief-new.txt`: exit status and Chief's stdout/stderr, or a recovery/startup-failure note.

The existing `<stem>.outcome.md` records `applying` before startup, `applied` with
`result: chief task <id>` on success, or the additive `failed` disposition with Chief's
message in `reason` and null `result`. After any launch error or timeout, a matching
task.json makes the outcome applied instead: chief-new.txt keeps the error and decide reports
that the task exists. If no task exists, the failure says the task ID is free; a new request
can retry. An unreadable or mismatching task is reported without claiming the ID is free.
A failed request is terminal. Rejecting records the existing `rejected` disposition. Interrupted retries use the
original actor/time/approval and archive; a matching task is recorded without another startup.

Compatibility: no object fields, statuses or schema versions change. Older versions list
build proposals as unrecognized; older outcome validators do not understand `failed`.
Existing requests without `trust` remain valid and default to false. No existing data needs
migration; keep these new proposal/archive files when downgrading.


## R8 B3 — Imported build results and Evidence draft citations

A confirmed `toulmin build import NAME S-NNN --confirm` (or the corresponding decide item)
archives one applied build request's done/abandoned task under
`projects/NAME/runs/<UTC>-build-S-NNN-result/`:

| File | Meaning |
| --- | --- |
| `task.md` | Reported task fields, original Spec/task IDs, pinned head, review facts, `progress_source` (selected absolute path or “not reported”) and missing-material diagnostics. Embedded worker text is data. |
| `commits.txt` | `git log --oneline base..head`, or an explicit unavailable-material note. |
| `diffstat.txt` | The base-to-head diffstat, or an explicit unavailable-material note. |
| `review.md` | Chief's review text when present; otherwise an explicit “not reported” stub so Evidence provenance stays valid. |
| `progress.md` | Optional worker progress: Chief's task-directory copy first, then `<worktree>/.chief/progress.md` if the copy is absent. |
| `import.json` | Frozen import intent, progress journal and terminal receipt (schema below). |

The head is review.head when reported, otherwise the repository's task-branch tip. Missing
base/head fields remain unknown; a missing repository refuses a fresh import. A removed
worktree does not prevent importing commits from the repository and Chief's progress copy.
No worker text is executed or used as an instruction. Chief-side files are never written.
New task.md facts include Boolean `kickoff_at`, recording only whether Chief's task.json
contains that key, not its timestamp. A missing key becomes false. This adds no import.json
field or object-schema change; existing task.md archives/hashes remain valid and need no migration.
Imported review/progress text is limited to 1,000,000 bytes each, without truncation. Every
path component is opened without following symlinks; the leaf must be a regular file. A
reported worktree must be absolute, and its progress file must resolve inside it. Unsafe or
oversized material refuses import; absent optional material is reported explicitly.

`import.json` is a version-1 JSON object, kind `build-import`. Exact fields:
`schema_version`, `kind`, `spec`, `task_id`, `request` (workspace-relative applied build
proposal), `request_sha256`, `actor`, timezone-bearing `at`, `state` (done/abandoned), `claim`
(the Spec's current target/successor), nullable `head`, `verdict`, `reviewer`, `tool`,
`session_id`, `files` (artifact filename → sha256), `disposition` (applying/applied), nullable
`run` and `proposals` (filenames). It is not a manual index: facts are rebuilt by reading
requests, outcomes, import records and Runs. An applied record must name its implementer Run.

Artifacts and the applying record become visible together before a Run is published. The
Run ID is then recorded; completion records all emitted proposal filenames. Replay finds a
Run by its unique archive output even if its ID was not journaled, and exclusively publishes
only missing proposals. Changed artifacts or differing existing drafts cause an error,
never an overwrite. Interrupted imports use the frozen workspace snapshot, including the
original actor, and can resume without access to Chief. A completed import is idempotent.

The imported Run has role `implementer`, model `<tool> (Chief worker; model not reported)`
(or an explicit not-reported tool; `<tool> via <command>` when the applied request named a
worker command, read from the request after checking its recorded digest), session_id from Chief or null, input_files containing
the Spec and output pointing at this archive. Status is completed for done, failed for
abandoned. Completed imports draft three proposals, without applying them:

1. `decision-<UTC>-build-S-NNN.md`: related to the Spec; propose awaiting-acceptance.
2. `evidence-<UTC>-build-S-NNN.md`: supports the current Claim; computation, model-asserted;
   provenance cites archived task.md and review.md; Material names head and Chief's report.
3. `ruling-<UTC>-build-S-NNN.md`: status awaiting-acceptance, decision cites that Decision
   draft's filename, and `links: {evidence: [evidence-<UTC>-build-S-NNN.md]}`.

An Evidence filename in a ruling's links.evidence resolves through its applied outcome to
E-NNN. Pending, interrupted, rejected or failed Evidence proposals cannot be cited as formal
Evidence. A status change still requires an applied active Decision naming the Spec. Abandoned
imports create only the failed Run, with no Evidence, Decision or ruling proposals.

Compatibility: additive auxiliary storage and Evidence-draft citation syntax; object v1 is
unchanged and existing data needs no migration. Older versions do not offer imports or resolve
Evidence filenames in rulings. Once applied, the Spec contains ordinary E-NNN/D-NNN links.


## R8 B4 — Deterministic verification archives

`toulmin build verify NAME S-NNN` previews the frozen checks and execution conditions;
`--confirm` (or applying its decide item) executes them. An eligible Spec is
awaiting-acceptance, its latest completed import names a head commit, and no passing
verification of that head has been recorded. An interrupted journal can be finished even
if its follow-up ruling was already applied. Completed passing verification is idempotent.

`projects/NAME/runs/<UTC>-verify-S-NNN/` contains:

| File | Meaning |
| --- | --- |
| `output.md` | Each frozen command, exit status or “timed out”, elapsed seconds, stdout and stderr. Each stream is capped at 64 KiB and marked when truncated. |
| `environment.txt` | OS, Toulmin Python and git versions, PATH reported by sh in the clone, resolved `sh` path, source repository, pinned head, and execution boundary. S3's Repository line includes the resolved path and its selection reason when recorded. A failed PATH probe is explicit; no check interpreter is inferred. |
| `verify.json` | Version-1 `build-verification` intent, checkpoints and terminal receipt, described below. |
| `checkpoints/<sha256>/` | Immutable output/environment snapshots published before the journal switches to them, including partial/interrupted results. |

Collisions within a UTC second receive `-2`, `-3`, etc.; proposal filenames use that same
archive basename. The clone itself is outside the workspace and source repository and is
deleted after the attempt. Source refs, worktrees and files are not changed by verification.
The checks themselves are executed with the researcher's full local permissions, without
network isolation; they can have effects outside the clone.

The exact verify.json fields are `schema_version`, `kind`, `spec`, `task_id`,
`import_archive`, `contract` (workspace-relative archived contract.json), `contract_sha256`,
`spec_sha256`, `repo`, pinned `head`, current `claim`, `checks`, `timeout_seconds`, `actor`,
timezone-bearing `at`, `results`, nullable `files`, nullable `snapshot`,
`execution_completed`, `disposition` (applying/applied), nullable `run`, `proposals` and
`previous`, plus optional nullable `repo_reason` (S3). The `repo` field is the chosen
execution repository; repo_reason records why that path was chosen. Old journals without
repo_reason parse as null and keep their recorded path. Check results contain `command`,
nullable integer `exit_status` (null means
timed out), nonnegative finite `duration_seconds`, bounded `stdout`/`stderr`, and Boolean
`stdout_truncated`/`stderr_truncated`. Results must match the frozen commands in order.
`files` maps output.md/environment.txt to sha256 digests; `snapshot` names their immutable
checkpoint. `previous` retains checkpoint paths from earlier interrupted attempts.

Intent is published before execution. Checkpoints are published completely before verify.json
references them, so interruption cannot leave a journal pointing at partially rewritten logs.
After a mid-execution interruption, the next apply retains its snapshots and starts all checks
again in a new clone; earlier setup/check effects are not assumed to survive. Once completed
results are durable, replay only finishes the Run/proposals and never reruns checks. Run
recovery uses its unique archive output; proposal publication is exclusive and byte-checked.
Changed checkpoints, public artifacts, contracts or existing drafts are refused, not repaired.
S3 chooses the archived contract repo if it contains the pinned commit, otherwise a distinct
current [repos] entry for the project containing it. Both failed candidates and reasons are
reported together. The contract/checks are never rewritten. Interrupted verification keeps
its chosen repo; a missing/unusable repo or absent pinned commit refuses recovery rather
than switching. Completed passing records remain idempotent. Older builds reject the new
journal field; use S3 for its recovery. Existing journals need no migration, and completed
Run/Evidence objects retain their existing schema.

The Run has role `verifier`, model `none (deterministic re-run by toulmin)`, human source
attributed to the confirming researcher, null session_id, input_files [the Spec, archived
contract.json], and output pointing at this archive. Its status is completed for passing,
failing and timed-out checks: completion records the execution, not scientific acceptance.
An attempt that cannot prepare its clone remains a recoverable applying journal.

All checks exiting 0 produce Decision, Evidence and ruling drafts named
`KIND-<UTC>-verify-S-NNN[-counter].md`. Evidence supports the Spec's current Claim, is
computation/verified, and its verification method is “re-ran the frozen S-NNN checks in a fresh
clone at <head>”, with the result and artifacts output.md/environment.txt. Provenance cites
both files. The Decision is related to the Spec; the ruling proposes passed and cites both
the Decision and Evidence filenames. Each still requires the researcher's apply. Any failed
or timed-out check produces no proposals. Records and failed outputs remain available.

Compatibility: additive archives/journals only; object v1 and prior build/import records are
unchanged. No existing-data migration is needed. Older versions can read the ordinary verifier
Run/Evidence once applied, but do not offer verification items or interpret verify.json.

## S2 — Workspace and machine-local Chief configuration

Both `tools/chief.toml` and optional `tools/chief.local.toml` accept `command` (nonempty
shell-quoted argv string, executed without a shell), `home` (absolute path or empty), `tool`
(codex/claude/antigravity), `budget` (positive integer rounds and positive finite hours),
Boolean `trust`, positive finite `verify_timeout_seconds`, and `[repos]` (project → absolute
code-repository path). `~` is expanded in home and repository paths before absolute-path
validation. Config files and their parents use Repository path/symlink confinement rules.

Each file is validated independently; errors name their source file, even if another file
would override the invalid value. Local explicit keys override portable keys; budget is
replaced as one complete rounds/hours value. Repositories merge per project, with local
entries winning. Omitted values retain chief.toml or the existing defaults. An empty home
still selects AOE_CHIEF_HOME, otherwise ~/.local/state/aoe-chief. Chief's own config/authentication
files are never read by this loader.

New setups put machine keys (`command`, `home`, `[repos]`) in the ignored chief.local.toml;
tool/budget/trust/timeout can remain portable. For example:

```toml
# tools/chief.local.toml
command = "python3 ~/aoe-chief/chief.py"
home = "~/chief-state"
[repos]
example = "~/code/example"
```

Draft build uses the merged configuration to prefill repo/tool/budget/trust. Existing
chief.toml files containing machine keys remain valid unchanged; no automatic relocation or
rewrite occurs. No research-object schema or existing archive changes.
