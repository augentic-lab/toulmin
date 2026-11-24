# Gemini independent reviews (GM1)

Gemini is an optional model for `review`, `crossval` and `synthesize`, through the
Antigravity CLI (`agy`). Its adapter name is `antigravity`; a workspace alias such as
`gemini` names your selected model. This is separate from Chief's existing Antigravity
worker. [GM2](gemini-native.md) separately supports native `toulmin open`/AoE research
bindings; native sessions use the normal agy configuration rather than GM1 isolation.

## Choose the supported subscription entry

Google ended personal free/AI Pro/AI Ultra access through the old Gemini CLI on
2026-06-18. Those accounts use Antigravity CLI. Do not install the old `gemini` CLI
for this integration or silently switch to paid API credentials.

- [Google's consumer deprecation notice](https://developers.google.com/gemini-code-assist/docs/deprecations/code-assist-individuals?hl=en)
- [Antigravity headless protocol](https://antigravity.google/docs/cli/headless/)
- [Settings and permission rules](https://antigravity.google/docs/settings?tab=cli)
- [Global permission wildcards](https://antigravity.google/docs/permissions/)

Install and sign in to `agy` using its official instructions, then run `agy models`.
In the workbench's `tools/models.toml`, add a model available to your account:

```toml
[models.gemini]
adapter = "antigravity"
command = "agy"
model = "gemini-4-neon-high" # example; choose an actual ID from agy models
```

An explicit model is required. The adapter refuses a missing or different reported
selection. The report identifies the CLI-selected model; it does not independently
attest which weights the remote service used. Optional typed `effort` accepts agy's
levels; other native arguments cannot replace the isolation contract.

Preview and start a narrowly selected round using the existing confirmation boundary:

```sh
toulmin review NAME --models gemini --personas reviewer-skeptic --dry-run
toulmin review NAME --models gemini --personas reviewer-skeptic --confirm
```

The ordinary actor requirement still applies. Existing workspaces can add this table
without reinitializing or migrating data. Nothing adds Gemini to default rounds or
changes their budgets. Add it to an explicitly bounded profile when appropriate.

## Independent input and credential handling

Every invocation uses a new empty workspace and a new temporary HOME. Toulmin copies
only `~/.gemini/antigravity-cli/antigravity-oauth-token` there, with mode `0600` inside
the private temporary directory. You may select a different login source using
`env = { HOME = "/absolute/login/home" }` in the model table. That HOME supplies only
the token; the model process receives a separate disposable home. The original login
file is not modified, and no token is written to research archives.

Global instructions, MCP configuration, plugins, hooks, history and user settings are
not copied. The workspace is outside the research repository. Runtime settings pin
strict permissions, deny file/command/web/MCP actions, turn off extra AI credits and
disable slash-command expansion. Inputs arrive as one streamed user message on stdin,
so large prompts do not hit command-line length limits. No conversation is resumed.
Tool/subagent activity in the event stream makes the review fail, preserving its
answer for inspection. These controls rely on the installed CLI honoring its documented
HOME and permission behavior; fake-provider tests alone cannot establish that property.

The temporary login copy and session state are deleted after the process completes or
is killed on timeout/cancellation. A hard host/process crash can leave a private temp
directory; treat it as credential material and remove it locally. No automatic sweep
of other sessions is performed. If the source login expires, sign in again; the adapter
does not synchronize refreshed credentials back to the source home.

## Archives and compatibility

Successful calls use the existing Run, prompt.md, output.md and usage.json formats.
The reported selection and conversation ID are retained. Usage records keep input,
cached input, output and thinking counts as reported, without estimating price.
Failures retain diagnostics and any streamed partial answer, including on timeout;
the shared process runner kills the process group. Nothing intakes Objections, makes
rulings or changes stages automatically.

No L1/L2 format or protocol changes, new Python dependencies or data migrations are
needed. AoE coordinator sessions, resumable exploration, API-key authentication and
changes to Chief are outside GM1. Real comparison evidence is agent-run evidence;
researcher acceptance and any claim of better research quality remain separate.
