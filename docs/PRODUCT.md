# DistrictSync — Product spec (narrative)

> The durable, human-readable product spec for the DistrictSync desktop cockpit (the Flet 1.0
> rebuild, IA-1..IA-9). The per-surface sections describe what LANDED; the personas, the three
> journeys, the trust bar, and the resolved 0029 direction describe the durable product truth the
> cockpit serves and the approved direction it is evolving toward. It is distinct from any
> machine-readable acceptance-criteria spec produced by `/product` — this is the prose the whole
> rebuild has been serving, kept honest so the next agent inherits the intent, not just the code.

## Who it's for

A **non-technical BC school-district administrator**. They are not an engineer. They open
DistrictSync perhaps **2–3 times a year** — once to set it up, then occasionally to check it's still
working or to reconfigure after a change. Between those visits, the tool runs unattended every night
on a district server via the Windows Task Scheduler.

Because the audience is non-technical and the tool handles **student PII (FERPA-adjacent)**, one rule
is absolute: the admin is **never** shown a machine identifier, a filesystem path, a raw config id
(`sd48myedbc`), a raw ISO timestamp, a raw exception string, or a stack trace. Every surface speaks in
plain, calm, human language.

### The three hats — one admin, three moments

That one admin wears **three hats at three different moments**, and the cockpit has to serve all
three. (They are the same person, not three user types — but the job, the mood, and the stakes are
different each time, so the surfaces are reviewed against all three.)

- **The Installer (first run, ~once).** Job: *"Get this configured and prove tonight's sync will
  actually reach SpacesEDU, then walk away."* Wants a linear, verifiable path — district → folders →
  delivery → schedule → a checked "you're done, here's what happens tonight" — and cares about
  certainty, not features.
- **The Watcher (steady state, ~95% of the product's life).** Job: *"Tell me in one glance that last
  night's roster reached SpacesEDU — and if not, what to do."* Glances in occasionally, or after an
  email. Wants Home to be a trustworthy verdict and Run History to be a clean, district-scoped ledger.
- **The Firefighter (incident, rare + high-stress).** Job: *"Something's wrong — SFTP failed, the
  roster dropped, the schedule didn't fire — show me what, and the shortest fix."* Wants honest
  fault-naming and a routed fix path that lands where it says and keeps "you are here" truthful.

Beside that admin sits **the vendor operator** (SpacesEDU/myBlueprint support and the owner). Same
surfaces, different need: they must be able to see **every** district — to reproduce a partner's
view, to configure a test machine, to build a new district's mapping. They are a second *reader* of
the same cockpit, never a second product: anything built for them (an all-districts view, a raw
config id shown as a support hint) stays plain, visible, and **never gated behind a secret**.

## The job-to-be-done

> *"When my district's roster needs to reach SpacesEDU, I want the nightly sync to just work — and
> when I check in, I want to trust it ran and delivered, in words I understand."*

## The promise

A **verdict-first cockpit**. Open the window and immediately know the one thing that matters: *is my
roster syncing?* The answer is a single health verdict (HEALTHY / WARNING / FAILED) with a
plain-language headline, before any detail or numbers. The nightly sync runs on its own; setup is a
calm, one-scroll flow; nothing ever dead-ends in jargon.

## The trust bar

DistrictSync is a **trust instrument**, not a feature console. Its entire value is the admin
*believing* the nightly sync works without watching it — and trust instruments die on unverified
assertions. So one rule governs every surface:

> **Never assert a state you didn't check. Every success names WHAT it checked and WHEN** — "we tested
> the connection to <host> as <user> just now and it worked", "the task is registered — next run
> tonight at HH:MM" — never a promise about the future, never a self-reported boolean standing in for
> a real check.

When a fact can't be checked right now (a schedule the OS won't report, a credential stored under
another account), the honest answer is *"we couldn't confirm this right now"* — never a green
borrowed from stale config.

## The design language

- **Verdict-first spine.** Every trust surface leads with a HEALTHY / WARNING / FAILED verdict (green
  / amber / red) and a plain headline. Detail and metrics come after, never before.
- **Plain language everywhere.** District names are humanized (`friendly_district_name`), never a raw
  config id. Times are relative phrases ("5 hours ago", "yesterday at 3:00 AM"), never a raw ISO
  (`friendly_timestamp`). Counts are safe scalars, never identifiers.
- **Category-only faults.** A failure is named by its *category* (ETL failed / didn't reach SpacesEDU
  / anomaly / data warnings / SFTP couldn't connect), never by echoing a raw error, path, column, or
  exception. The raw error belongs to the log, never to an admin card.
- **PII-free by construction.** The pure derivation models carry only counts, booleans, and plain
  strings — never a DataFrame, never a free-text `error` field. A roster row cannot leak into a
  headline because the shape that would carry it does not exist.
- **Never-crash floors.** A surface that fails renders a calm `ErrorCard` (a red-bordered card with a
  clear cause), never a stack trace. Graceful degradation (an unreadable log, a broken config) is a
  first-class calm WARNING output, not an exception.
- **Decouple reassurance.** Wherever the admin might worry they've broken something, the copy
  reassures them their nightly sync keeps running in the background and their existing files are safe.
- **Identification, never authentication.** Where DistrictSync asks who someone is, it does so to
  **shorten a list**, never to grant access. That register is held in the words (a reviewed copy rule, not a wired check): no "sign in",
  "log in", "verify", "unlock", "authorized", "account", "credentials"; no password field, no lock
  glyph, no artificial "checking…" pause. Nothing an admin can reach is ever withheld from them —
  every district mapping ships inside the exe, and the app must say so plainly rather than implying a
  gate it does not have.
- **No two selectable options may read identically.** A picker row is a decision, and two rows with
  the same words are a coin-flip an admin can lose (two SD51 mappings — rostering and attendance —
  ship the wrong files if confused). Every visible option must carry what
  distinguishes it (the district *and* what it produces). The two SD51 rows read identically until
  brief 0037 gave the attendance tier its own `district_name`, and any residual collision — a
  partner-authored mapping we do not control — is disambiguated at render time by appending the
  raw config id to every colliding row; that id is otherwise a muted support hint, never the
  difference.
- **Clean native close.** The desktop window opens fast and closes cleanly (zero orphaned threads),
  the way a native app should.

## Per-surface flow and states

### Home — the sync-health dashboard

The landing surface answers *"is my roster syncing?"* three ways (the band literals quoted below
are pinned verbatim against `home_status` by `tests/test_ui_flet_band_copy_parity.py`):

- If the install isn't set up yet (`needs_setup`), Home **IS the setup wizard** (0038 S6) — one calm
  welcome line above the first step, right there. The line knows what this install actually has, in
  **four** states, because each of the others would have made a promise we cannot keep. Every
  variant names only an artefact it has positively checked is there — that rule is what decides the
  count, and it cuts both ways (settings as well as run history):
  - brand-new — "Welcome — this takes about 3 minutes."
  - a readable run history — "Let's finish setting up — your files and run history are safe."
  - **saved choices but no runs**, *or* saved choices beside a run store that exists and would not
    open — "Let's finish setting up — everything you've already entered is safe." This is the
    variant a real abandoned-wizard upgrader hits most.
  - **nothing entered AND a run store we could not open** — "Let's finish setting up." Not new (the
    store's existence is a checked fact), but there is nothing on disk we are entitled to name, so
    the line reassures about nothing at all. Rare, and reachable: a readable-but-blank `config.json`
    — which the launch page's identity-only save creates — beside a damaged `history.db`.

  The line never carries a step count — the wizard's own "Step 1 of 5" indicator owns that, and two
  numbers on one screen contradict each other the moment either moves. The old hero that previewed
  the steps and pointed at the Setup tab is retired: a front door into the room you were standing in.

  **Rule — the band belongs to the LANDING, not to the wizard.** The Setup rail item runs the same
  wizard and shows **no** welcome line, and that asymmetry is the design, not an omission: Home is
  where the admin is *put*, Setup is where they *chose to go*, and only the first needs saying why
  a setup form is in front of them. The reassurance half ("your run history is safe") is a property
  of the STATE rather than of the arrival, so if parity is ever wanted it belongs **inside the
  wizard's first step, once** — never as a second band. A band bolted onto the Setup mount alone is
  exactly the per-mount divergence the rendered-text/label equality test between the two mounts
  exists to catch: a rail item and a hosted wizard that drift apart are two wizards.
- Otherwise Home derives a single **verdict** from the newest run record (`derive_home_status`): a
  HEALTHY "Your roster is syncing" whose detail names when the sync landed and how big the roster
  was ("It included 4,812 students"), or an amber/red WARNING/FAILED with a plain headline and a
  routed fix button. **The metric-tile row retired at 0038 S7.** It only ever rendered on the happy
  path, and the one thing it carried that the verdict does not — *does this roster look the right
  size?* — moved into the healthy line. The size number names whatever entity the district's own
  config actually produces (students, attendance rows, courses), because the run record writes every
  entity count with a defaulted zero and cannot tell "this config doesn't emit Students" from "the
  roster collapsed"; when that answer is unknowable the sentence is simply absent — including when
  the run on record came from a DIFFERENT district than the one saved now (switching mappings does
  not re-register the nightly task, and Convert can run a district it never saved, so the two
  legitimately diverge). **Per-entity counts move to Run History for the rostering and
  myBlueprint+ entities. An attendance district's row count reaches exactly ONE place — the healthy
  size sentence above** — because that table's columns exclude `StudentAttendance` by design; and
  because the sentence rides the healthy verdict only, a warning or failed attendance run shows its
  size nowhere. That is an OPEN gap tracked on the DSYNC Jira board, not an accepted residual.
- Below the verdict block (and the identity cards) sits a **quick-action strip**: Convert / Run
  History / Settings, minus whichever destination the fix button already offers. **Exactly one
  filled button exists in every state** — the fix when there is a fault, "Convert now" when there is
  not. Before S7 the healthy dashboard had none at all.

States:
- **Loading** — reads the run store synchronously; fast.
- **Empty (nothing recorded)** — a calm "No runs recorded yet" WARNING (never red), naming the
  nightly time only when the read-back CONFIRMS a live task (a merely-registered one names no
  time), and naming no nightly at all when nothing confirms or records one.
- **Empty (store predates this update)** — "Run history starts fresh here" (see Journey 2).
- **Empty (only failed Convert attempts)** — "No completed sync recorded yet" (plan 0053 S5). A
  failed manual Convert never sets the verdict (owner decision D14 — see Journey 2), so an install
  whose run history holds nothing else lands in the empty state — but not on either headline
  above: Run History lists those attempts, and the store stamp the upgrader's line keys on is the
  attempt's own. A calm WARNING, never red.
- **Degraded** — the store couldn't be read: "Sync status unavailable" WARNING, reassuring the nightly
  sync may still be running.
- **Stale** — a clean success that's simply too old (>~1.5 nightly cycles): "No recent sync" WARNING.
- **Nothing to send** *(owner ruling 2026-09-30)* — an attendance-only district's night without
  absences (every absence file present, none with rows): a HEALTHY success that wrote and sent
  nothing, so the detail says exactly that — "No absences were recorded, so there was nothing to
  send — nothing was written or delivered." — instead of "files were written", and carries no size
  sentence. Run History's banner says the same; Convert shows "Nothing to send".
- **Failed** — "Last sync failed", and the detail says WHAT KIND of problem it was, from the run's
  bounded failure category (an export file missing a column, an unreadable file, the output folder,
  the district mapping…) — only a missing, row-less or unreadable input names the input folder. The same words
  appear in Run History and on Convert's error card (plan 0053 S3). Since the owner's decisions of
  2026-09-28 (S13c) two more stops read here, and the DETAIL names what stopped them (the headline stays
  "Last sync failed"; the category headlines below are Convert's error card only): a file the district's
  mapping lists that is missing or has no rows ("“StudentSchedule.txt” is missing from the input folder or
  has no rows…"; the card reads "A file your sync needs is missing or empty"), and an output that came out
  empty ("This district's sync built no classes…"; the card reads "No classes came out of your export") —
  as does a School Year column missing from its export (the detail names the column “School Year”; the card
  reads "An export file is missing its “School Year” column"), and — owner ruling 2026-09-30 — a Class
  Information export missing the school number that blended-class matching links by (the detail names
  “School Number”). It closes with "nothing new was
  saved" unless the record shows an upload that failed, when it says nothing was sent — a record
  cannot tell whether delivery was requested, so it never claims more than it shows.
- **Part of the sync was skipped** *(the reader ships in plan 0053 S3; a run can only produce this
  state from S4, when a problem with one isolatable file stops leaving the whole roster undelivered)*
  — a completed run that left one of its files out: "Your roster synced without family contacts"
  WARNING, routed to Run History, with what to re-export. Since the owner's decisions of 2026-09-28
  (S13c) family contacts are the ONLY file a completed run can leave out: a problem with any other
  file stops the night (Failed, above). Since plan 0053 S8 (owner decision D5) family contacts that
  simply came out EMPTY read the same way — every contact filtered out, a column the mapping reads
  missing from the export, or the export missing or empty (an attendance file present with no rows is
  a normal night and stays green) — and the detail closes with what would change it. It is derived from that run's own record,
  so it repeats every night the file stays broken, and a later "deliver the saved files" does not
  turn it green. It outranks the smaller-than-usual anomaly and keeps any data-warning count as a
  second sentence.
- **Error** — the never-crash floor renders an `ErrorCard`, never a trace.

### Convert — ad-hoc, on-demand conversion

The admin picks a GDE input folder and runs a conversion on a background worker thread (the window
never freezes). The result is a verdict + entity tiles + a collapsible quality report. Before running,
the form names **where files will be written**; a conversion refuses to run without an **explicit
district** (no alphabetical fallback) and a **set output folder** (no silent write into the input
folder). Anomalies (>20% drops) gate delivery behind an explicit acknowledgment; a single-flight guard
prevents double-runs; SFTP delivery is pre-flighted.

States:
- **Empty** — no folder picked yet.
- **Output known (pre-run)** — a read-only caption names the resolved output folder ("Files will be
  written to … — change it in Settings"). No district chosen → a "Choose your district" placeholder and
  Convert disabled; no output folder set → Convert is blocked with a routed "Set your output folder in
  Settings first" (D9/D10 — no silent fallback into the input folder).
- **Running** — a spinner while the worker builds the roster.
- **Needs-ack** — a WARNING that some files look much smaller than usual; the admin reviews before
  delivering. When the smaller file is one the run left out (plan 0053 S4), the prompt also says why.
- **Output findable (post-run)** — a committed run shows the output folder + an "Open folder" button.
  The path is app-owned config (never student PII), so it lives at the view layer and never enters the
  PII-free result model.
- **Part of the sync was skipped** *(produced from plan 0053 S4)* — a completed conversion that left
  one of its files out (or, since S8, produced one empty for a reason that warns) reads as a WARNING
  with Home's exact wording, never as a clean conversion.
- **Error** — a category card worded from the failure's TYPE (plan 0053 S3), never its message: the
  same words Home and Run History use for that category, with only a missing or unreadable input
  pointing at the input folder, and a closing line that says nothing new was saved (or nothing was
  sent, when delivery was requested — for a refusal status and a crash alike). The raw exception goes to the log, never the card.

### Run History — the read-only log of nightly runs

A verdict banner (the same "is my sync OK?" answer as Home, over the same latest record, so the two
can never disagree) above a read-only table of recent runs. The table carries **no error column** —
each run shows a plain time, a category-only status label, per-entity counts, an SFTP glyph, a
warnings count, and a plain duration. A raw error cannot be rendered because the row shape has no
`error` field.

States:
- **Empty** — no runs yet: a calm WARNING.
- **Part of the sync was skipped** *(produced from plan 0053 S4)* — the banner carries Home's exact
  wording and the row reads "Delivered · 1 file skipped" (or "Completed · …" when nothing was sent) —
  for a file left out by a problem and, since plan 0053 S8, for one produced empty for a reason
  that warns.
- **Degraded** — history unavailable (log unreadable): a calm WARNING, not red.
- **Error** — the never-crash `ErrorCard` floor.

### Setup — a first-run wizard that graduates into Settings

**First run is a five-step wizard** (D8, as of Slice 8; order revised 2026-07-15 — District leads):
**District → Folders → Delivery → Schedule → an honest checked finish line**. A "Step N of 5" indicator + Back move through it; Enter/Continue
advances only when the step's own gate is satisfied (the same predicate the disabled button
enforces); focus moves to the new step's first field. **Schedule and Delivery are skippable** ("Set
up later") so the first success isn't gated on having a Windows password and a live SFTP credential
in hand. The wizard **resumes from real state** — the first step that isn't truthfully done, derived
from validated folders + the live schedule read-back + a keyring check, never a stored cursor — and
**reconciles** against side effects already performed ("already scheduled — daily at HH:MM" from the
read-back; "a delivery password is already saved" from the keyring) instead of double-registering. No
single step marks the install "set up"; **only reaching the finish line does**. The finish copy is
honest and adaptive — it names what was checked and when (schedule tested / delivery tested just now /
a deferred step to set up later), never a future guarantee — and is joined by a calm **checked-summary
card** (no celebration/confetti — a trust instrument): one row per input step (Folders / District /
Delivery / Schedule) showing configured (✓) vs deferred, with the concrete value (friendly district,
nightly time, "SpacesEDU"). The card derives from the same facts as the copy, so it can never
contradict it — a stored/tested credential reads "Delivery configured", never "data was delivered". No
district is ever pre-selected (a "Choose your district" placeholder; auto-selected only when exactly
one config exists).

**Once completed, the same surface becomes Settings** — the flat sectioned scroll (folders + schedule
+ delivery), retitled **"Settings"** (the rail label stays "Setup" for spatial memory), with a
one-time transition cue. It carries **one reconciling Save**: when a field baked into the scheduled
task's action (input/output folder, district, SFTP flag, run time) changes and a schedule is live,
saving re-registers the task through the same register flow so tonight's run uses the new settings.
The register/unregister and SFTP test/save flows are the same ones the wizard's Schedule/Delivery
steps use — one register flow, one keyring-write path.

**The seasonal pause (v3.8.0)** lives in the Schedule section of both modes: an opt-in school-year
window (MM-DD start/end, pre-filled from the district's academic calendar) that lets a partner be
set up ONCE and left alone — the nightly sync runs during the year, pauses over the summer, and
resumes every fall on its own. It is deliberately an *app-level* window, not an OS one: the
scheduled task stays a plain daily trigger and the app decides each night, so there is nothing to
re-arm annually and no elevation is ever needed. It is config-only — changing it never re-registers
the task. During a pause Home reads a calm HEALTHY "Paused for the summer — resumes <date>" and the
missed-run/stale warnings correctly stay silent (no run is expected); Home, the Run History banner
and the Setup badge all read ONE `sync_window_paused` fact so they cannot disagree. The pause never
hides a real fault: a FAILED last run, and a schedule the OS confirms is GONE, both outrank it —
because "resumes <date>" over a deleted task would be a lie.

Saves are **structurally gated** — the Save/Continue button stays disabled until the inputs validate,
so an invalid path can never reach the config. The schedule + delivery sections behave identically in
both modes (an off-thread schedule read-back readout, an Unregister affordance, save-after-success, a
side-effect-free "Test connection").

Every error card reads in the same calm, verdict-first voice (as of IA-9):
- **Validation error** — "That run time isn't valid" / "That SFTP host isn't allowed" with a fixed,
  actionable hint (enter HH:MM; pick from the dropdown) — never echoing the admin's raw input.
- **Credential save failure** — "Couldn't save the SFTP credential" with fixed category prose ("Try
  again, or run DistrictSync as the account the nightly task uses.") — never the raw keyring
  exception.
- **Credential unreadable** — a FAILED verdict explaining the credential couldn't be read back on this
  account.
- **SFTP test failure** — "SFTP connection failed" with a **bounded, category-mapped reason**
  (`friendly_sftp_reason`): the username/password was rejected, the host couldn't be found, the server
  couldn't be reached, or the remote folder wasn't accessible — with a mandatory catch-all. The admin
  learns *why* (the category their next action differs on) without ever seeing a raw paramiko/socket
  string.

### Mapping — review and switch the active district config

The admin reviews the active district mapping — its friendly name and the plain-language list of
output CSVs it produces (derived by the same empty-means-all rule the pipeline uses, so the summary
can never disagree with what actually ships) — and can switch to a different **pre-built** config
(a gated Apply). A broken partner-authored config is rendered calmly as a degraded summary (Apply
disabled), never a raw Pydantic/OS error. The raw `sis_type` appears only as a muted secondary
technical hint, never the primary label.

Since plan 0044 this surface is also the way into **self-service district setup** on an install that
is already running: one door to set up a district that isn't listed, and — only on a mapping that was
added on this computer — one to change how it is set up. Switching to a district that was added here
is gated on a passing test conversion of the mapping as it currently reads, so a hand-edited file
cannot become the active district by way of Apply.

States:
- **Degraded config** — a broken YAML renders as a safe degraded summary, calmly.
- **No-op / broken Apply** — the Apply button is disabled when there's nothing valid to switch to.

### Help — a link-out to answers and a human

A static surface: a friendly greeting, a link to the SpacesEDU Help Centre knowledge base, and a
selectable support email. Rendered as selectable text (not just clickable) so it works even if
`launch_url` no-ops. No async, no failure surface.

## The three journeys

The six surfaces above are the map; these are the routes the three hats actually walk, with the
state each step owes the user.

### Journey 1 — First-run setup (the Installer)

A single guided path that ends in a checked promise: **district → folders → delivery → schedule → a
verified "you're set up" summary**. Schedule and Delivery are skippable ("set up later") so the first
success isn't gated on having a Windows password and live SFTP credentials in hand. (Delivery
precedes Schedule so the nightly task's `--sftp` flag is baked from a committed delivery choice at
registration time.)

- **Empty / start** — one front door: Home IS the wizard while unconfigured, never three competing
  entrances.
- **Per step** — a valid/invalid inline state; the step advances only when its own gate is satisfied.
- **Schedule (async)** — a UAC prompt in flight ("waiting for the Windows permission prompt…"),
  declined, failed, or timed out — each named; success is confirmed by reading the task back, not
  assumed.
- **Delivery (async)** — testing / worked / failed / skipped; a success names the host and user tested.
- **Finish** — an honest, adaptive summary (never confetti): the adaptive copy (what was checked,
  when, and what happens tonight — or "add a schedule / delivery whenever you're ready" when a step
  was skipped) plus a checked-summary card listing each input step configured-vs-deferred. Reaching
  the finish line — not any single step — is the only thing that marks the install "set up".

### Journey 2 — Daily trust check (the Watcher)

Open → read one verdict → done. Home derives a single HEALTHY / WARNING / FAILED verdict over the
newest run record — skipping a FAILED MANUAL Convert attempt (owner decision D14, plan 0053 S5).
Home answers "is the sync healthy?", and one failed hand-run attempt after a good nightly does not
make the nightly unhealthy; the admin saw it fail on the Convert screen, and Run History lists it.
A manual SUCCESS still counts (a hand-run fix of a failed nightly genuinely repairs it), and so
does a failed nightly or command-line run. The Run History banner and the Setup badge read the
same filtered record, so the three cannot disagree.

- **Loading** — a synchronous local read; fast, no spinner needed.
- **Empty (nothing recorded)** — a calm *"No runs recorded yet"*, naming the nightly time only when
  the read-back CONFIRMS a live task. **This includes an install that has just finished the wizard.** Until
  0038 S7 that admin was shown the upgrader's copy below, because the discriminator OR-ed in "has
  finished setup" — a flag the wizard flips on save — so a brand-new install was told about "an
  earlier version" it had never had, at the one moment it had just set the product up.
  **The headline speaks about the LEDGER, not the world**, and deliberately so: `history.db`
  shipped in v3.5.0 with no backfill, so an install upgrading from v3.4.0 or earlier lands here
  after months of nightly syncing, so the flat assertion this replaced was false for it. For
  the same reason nothing in this state NAMES a nightly sync unless one is positively signalled
  (a confirmed-live read-back, or this install's own record that it registered one) — an admin who
  skipped the Schedule step must not be told about automation they declined.
- **Empty (fresh store, existing install)** — *"Run history starts fresh here"*, never a bare "no
  runs recorded" (the store starts clean at this update; there is no backfill). The discriminator is the
  store's own birth stamp — the only artefact that is evidence a run was once recorded — and the
  claim stays conditioned ("if you used an earlier version"), because a re-created store cannot
  prove which build wrote it. Home and Run History read that rule from ONE shared predicate, so the
  two surfaces cannot describe the same install differently.
- **Healthy** — the verdict, its one roster-size number, and the quick-action strip, greeting the
  *current* district.
- **Warning / failed** — the fault named by category + a fix path that routes and keeps the nav
  highlight truthful.
- **Degraded / error** — "sync status unavailable" or a calm ErrorCard, never a stack trace; a Refresh
  affordance re-checks in place for the Watcher who leaves the window open overnight.

### Journey 3 — Incident recovery (the Firefighter)

Home or Run History names the fault → a routed fix path → resolved. A previously-configured install
whose schedule broke lands on Home with a WARNING and a fix path into Setup's schedule section —
**never** back in first-run onboarding (the Firefighter is not a newcomer).

- **Fault named** — category only (ETL failed / didn't reach SpacesEDU / anomaly / schedule not
  firing), never a raw error.
- **Routed** — the fix CTA navigates *and* moves the "you are here" highlight; orientation never
  breaks mid-incident.
- **Output findable** — a locally-successful convert shows its output folder + an "Open folder"
  button, so manual delivery is possible when the nightly path is down.

## What "good" feels like

Calm, legible, reassuring. An admin opens the window, reads one plain sentence, and knows their
roster is syncing — or, if not, exactly what category of thing to check next and how. They close the
window trusting the nightly sync keeps running. No jargon, no dead ends, and **never** a raw machine
string.

## What's deliberately out (today)

- **The full column-mapping editor.** Authoring a brand-new *column* mapping in-app (the visual
  field-mapping editor, row filters, headerless files, attendance) is scope-locked to a later epic
  (IA-8b) on the backlog. A district's own **district-shape** mapping is no longer out — see
  *self-service district setup* — but the column layer stays vendor-authored.
- **Bundled offline docs in Help.** Help links out to the SpacesEDU Help Centre rather than rendering
  the bundled `docs/` markdown in-app. In-app offline docs are a future consideration, not shipped.
- **Management / multi-district views.** DistrictSync is a single-district admin's cockpit. Aggregate
  or fleet-management views are out of scope.

## Resolved product direction (program 0029 — trust & professionalism redesign)

A 2026-07-08 field test of the shipped Flet cockpit surfaced a pattern: the UI repeatedly **asserted
state it never verified**. Program 0029 is the response. The product decisions below are **resolved**
(user-approved 2026-07-08) and are the durable direction every 0029 slice builds toward — distinct
from the "what landed" descriptions above, which remain accurate for the pre-0029 build until each
slice lands.

- **One combined redesign program**, not a scatter of patches.
- **Setup becomes a wizard → settings hybrid.** First run is a stepped wizard with a checked finish
  line; once complete, the same surface graduates into a flat **Settings** scroll for edits. The
  Schedule and Delivery steps are **skippable** so the first success isn't gated on an admin password
  and live SFTP credentials being at hand.
- **Explicit district everywhere.** No silent default; "Choose your district" until chosen;
  auto-select only when exactly one config exists; Convert refuses to run without an explicit choice.
- **One front door.** While unconfigured, Home HOSTS the wizard — so the front door and the work are
  the same surface. The Setup rail item mounts that same wizard (one wizard, two ways in, resuming
  from the same real state), never a second, differently-worded entrance.
- **Stable nav order.** The rail order is fixed (spatial memory is protected); a newcomer is guided by
  the initial selection + a "needs attention" badge, never by reordering the rail.
- **Output visible at the view layer.** The resolved output folder is shown before and after a
  convert, with an "Open folder" button — the folder path is app-owned config, not student PII, so it
  lives at the view layer and never enters the PII-free result model.
- **Provenance-honest checks.** "Test connection" names the host, user, and credential source it
  tested, and writes nothing to the keyring on the test path.
- **Run history is a district-scoped, store-backed ledger.** Runs are written to a per-user SQLite
  store (both the nightly and the manual paths), scoped to the district. It **starts fresh at this
  update** — no backfill (the only source, the diagnostic log, is ~98.6% test pollution); the empty
  state says so honestly.
- **Per-operation UAC elevation.** Registering the schedule self-elevates via a normal one-time
  Windows permission prompt; the app itself stays non-admin. Started from an administrator session (an
  elevated prompt, or remote PowerShell / SSH as an administrator), it makes the change with no prompt, in a
  separate process that Ctrl+C or a closed window cannot stop halfway, nor a dropped remote session where
  Windows lets the process leave it (DSYNC-119).
- **A single per-user app-data home, industry-standard per OS.** The store, config, and logs move
  from `~/.districtsync` to the platform-standard user-data directory (Windows LocalAppData, macOS
  Application Support, Linux XDG), with a transparent, idempotent, one-time migration.

## Resolved product direction (brief 0037 — the front door, district identity, slim Home)

Owner-approved input (2026-07-27, `.claude/plans/0037-…`), resolved through Stage-1 discovery. These
are the durable product truths the batch builds toward — distinct from the "what landed"
descriptions above, which stay accurate until each slice lands.

**The front door is an identity page, and it is identification — not a gate.** Before the shell,
a first-run admin is asked for their work email. It resolves locally — by the email's **domain** —
against per-district staff-domain lists carried in the bundled mapping YAMLs (public organizational
facts, in the clear), and the only thing a match does is **scope the district
lists** (wizard District step · Settings · Convert · Mapping) to that district's own mappings.
Every other district appears in full whenever no match is on file. Four
rules make that honest and keep it honest:

- **It never withholds anything.** Every mapping ships in the exe, and an admin whose address
  matches no district sees all of them. Scoping is presentation, not permission — the domains are
  public, so typing one is not a claim anybody has checked. **(2026-08-04)** The per-surface "Show
  all districts" row was retired at the owner's request, so a matched admin's lists stay scoped
  everywhere; the escape moved to the INPUT — clearing the stored address in Settings widens every
  list again. That is a deliberate narrowing of *visibility*, and it changes nothing about what the
  product will convert for you.
- **It never fails closed.** An unreadable allowlist, a no-match, a typo, an air-gapped machine —
  every one of them ends with the admin *inside* the app with the full list. A no-match is a
  first-class path, not an error path: no lockout, no attempt counter, no delay, no red. The
  allowlist is a release artifact and will always lag reality; a new hire who isn't on it must be
  greeted exactly as well as one who is.
- **It never touches the network.** Resolution is a local comparison against domain lists carried
  in the bundled mapping files, so the front door works on a locked-down district server. The
  product therefore has no "connecting…" state to design — and must never fake one.
- **It never gates work.** Identity scopes lists and is shown, read-only, beside the support path in Help. It never gates a
  conversion, a delivery, a schedule, or the CLI — a scheduled nightly run of an install that never
  answered the ask keeps running byte-identically — the same output files and exit codes. Nor does it ever silently change the configured
  district: a mismatch between "who you are" and "what you're set up for" is surfaced as a question,
  never resolved by the app.

The stored email is the admin's own work address, held locally in the per-user settings file. It is
**never logged, never written to the run store, and never transmitted by the app** — the PII-free-by-
construction bar extends to it. It is changeable at any time in Settings, and the app re-asks
nothing once answered: a front door, not a turnstile.

**Home is the single front door, in both states.** While unconfigured, Home *hosts the setup wizard*
itself (one shared component, one derived-from-real-state flow — the Setup rail item mounts the same
wizard, so a hop between them resumes in the same place); the launch selection is Home in every
state. Once complete, Home is **one plain-language verdict line plus a few quick actions** — the
metric-tile dashboard retired at 0038 S7. The verdict derivation already encodes every fault category
(failed / didn't reach SpacesEDU / anomaly / data warnings / missed run / stale / paused / schedule
gone) with a routed fix, and the per-run numbers live in Run History and Convert; the one thing the
tiles carried that the verdict does not — a roster-size sanity check — is folded into the healthy
detail line. Home's remaining job is
unchanged and absolute: answer *"is my roster syncing?"* in one sentence, and *"will it run again?"*
where a schedule can be confirmed.

**Journey 4 — Upgrade in place (the Watcher who never asked for any of this).** An install that is
already syncing nightly must land, after an update, on exactly what it had: no wizard, no blocking
prompt, no changed district, no interrupted nightly run. Anything new we want *from* the admin is a
small, dismissible ask that sits **below** the verdict they came for, is shown once, and retreats
permanently into Settings when declined. The non-regression guarantee is the feature.

**Deliberately out of this batch.** The structured mapping creator is the next phase — until it
lands, "my district isn't listed" routes to a human (a prefilled support path) and never dead-ends.

**Landed since (plan 0044 — the self-service district editor).** That dead end became a door. "My
district isn't listed" still routes to a human, and now also offers the admin the option of setting
their district up themselves: a starting point, their district's identity, which CSVs to produce,
which grades to roster, and the file names their export actually uses — written as one small YAML in
their own profile, nothing becoming the active district until a real test conversion has passed
against it. The two doors are the first-run wizard's District step and the Mapping surface (which is
what makes it reachable on an install that is already running); the *column*-level editor stays out.
An updatable/served allowlist is out (changing a listed address needs a release; acceptable at this
district count). Failure notifications stay deferred: Run History and the Home verdict remain the
in-app truth.
