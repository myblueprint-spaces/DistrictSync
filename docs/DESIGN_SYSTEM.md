# DistrictSync Design System — "Branded Professional" (Direction B)

> **AUTHORITATIVE for the DistrictSync desktop UI (`src/ui_flet/`).** The design system lives as
> CODE (`src/ui_flet/tokens.py` = the only hex/size source · `src/ui_flet/components.py` = the only
> control factories) + this standard + the `districtsync-design` skill. Screens **never** hand-roll a
> style — they call the factories, which size against the tokens. The visual contract is the
> owner-approved mockup (Direction B, chosen 2026-07-15 from a 3-direction panel). Adopting the
> factories across the screens is Slice 2 of plan `0033`; Slice 1 ships the system + restyles every
> factory globally.

## Identity
The myBlueprint **navy owns the navigation rail**; the content stays white and quiet on a soft wash.
One brand-blue **filled** action per screen, a **toned verdict band** directly under a slim page
header, **navy tabular numerals** on calm metric tiles. Every element maps 1:1 onto Flet 0.85.3
Material primitives — solid fills, 1px borders, standard radii, 1–2dp shadows.

Two marks: the **myBlueprint "m" mark is the running window / title-bar / taskbar icon**
(`assets/myblueprint.ico`, sourced from the official myB favicon — transparent 16/32/48 layers,
resolved via `paths.window_icon_path()`); the **DistrictSync sync mark stays the EXE file icon**
(`assets/districtsync.ico`, baked by `flet pack --icon`) and the **sync glyph is the in-app rail
brand mark** (it signifies DistrictSync — "roster sync for SpacesEDU").

## Principles
1. **Verdict-first.** The health band ("did the roster sync?") is the top content element — a
   plain-language answer before any metric.
2. **ONE filled primary per screen.** Exactly one `primary_button` carries the screen's main action
   (or none, when no action on the screen can succeed, e.g. the grant window for a non-administrator);
   every other action is a `secondary_button` (outlined) or `text_button` (tertiary). This is *why*
   Direction B inverted the old filled-navy secondary to outlined.
3. **Colour is semantic-only.** Green / amber / red mean healthy / attention / failed and nothing
   else; the rail navy and brand blue are chrome/action, never decoration. Status is **never
   colour-alone** — every band/pill also carries an icon + plain words.
4. **Plain language.** Admin-facing copy uses the vocabulary map, never jargon: SFTP → "Delivery to
   SpacesEDU", GDE → "MyEd BC extract files", "config" → "district".
5. **Every failure routes to a fix.** A warning/failed band names the fault and offers the concrete
   fix in its `trailing` slot (e.g. "Open Setup"). That action is a `text_button` painted the band's
   own `color_on_*_tint`, or a `secondary_button`; it is **filled only when the band's fix is also
   the screen's one primary action** — principle 2 outranks this one, and an outlined border on a
   status tint measures ~1.6:1, under WCAG 2.2 SC 1.4.11's 3:1 for a component boundary (0050).
6. **Honesty.** A band asserts only **checked** facts (e.g. "delivered" only after a confirmed
   upload) — the trust architecture the UI was built on. A status line names what was checked and
   when. A saved setting is not a fresh check: never show it as one. A "will happen" claim rests on
   saved, read-back settings, never on a success seen earlier in this session. "Couldn't confirm"
   (no answer) never reads as "Couldn't do it" (refused), and a finish line matches what was
   actually done (skipped is not "all set").
7. **Identification is never authentication (0038).** The launch page asks who looks after the sync
   so the district lists can be shortened. There are no accounts, nothing is unlocked, and every
   mapping ships in the exe regardless. **Banned vocabulary in any admin-facing copy, doc or release
   note:** *sign in · log in · verify · unlock · authorized · account · credentials · access* — and
   the district-domain list is never described as *protected / secured / anonymous / not harvestable
   / encrypted*. It is a list of PUBLIC district domains used to shorten a picker; dressing it as a
   security control is the same lie in adjectives. (The SFTP and Windows-schedule sections keep
   "credential"/"account": those features genuinely have both. The ban is about the identity
   surfaces, not a repo-wide word ban.) Enforced by a word-boundary sweep over every launch-page
   state and over the Settings section's copy — `tests/test_ui_flet_identity_page.py`.
8. **No two options may read identically (0038).** Every row of a district picker must be
   distinguishable by its rendered text alone. Two byte-identical labels make the
   highest-consequence wrong click in the product — picking the wrong district ships a wrong roster
   — a coin toss. (`sd51attendance` shipped byte-identical to `sd51myedbc` until S3's
   `district_name` line; S5 added `mapping_catalog.disambiguated_labels`, the runtime
   disambiguator for user-dropped YAMLs, which appends the raw config id to EVERY member of a
   colliding group. Build picker rows through it, never from `district_name` directly.)

9. **A scoped list carries no per-surface escape — the escape is at the INPUT (2026-08-04).**
   Superseded rule: 0038 S5 put a text-tier "Show all districts" row at the foot of each
   scoped district list, and the owner retired it from all four pickers (wizard District step ·
   Settings folders card · Convert · Mapping) so an admin's district lists stay scoped to their
   own district everywhere. `components.list_scope_row` and the
   `mapping_catalog.SHOW_ALL_LABEL` / `SHOWING_ALL_LABEL` copy are **deleted, not deprecated** —
   do not re-add a widening control to a picker.

   What has NOT changed, and must not: **nothing is withheld.** Every mapping still ships in the
   executable; an admin whose address matches no district still sees all of them (the filter
   fails OPEN in every direction); the saved district and the working pick still ride every
   list; and the one deliberate escape is clearing the stored address in Settings → "Who looks
   after this sync" → blank → Save, which widens every list on the next mount. Rule 7 still
   binds anything written about the scoping: it is list scoping, never access control, so never
   word it as an unlock, a permission, or a verification.

## Tokens — single source: `src/ui_flet/tokens.py`
Never inline a hex or a px size in a screen or a factory arg; add a token, then reference it.

### Palette (hex · role)
| Token | Hex | Role |
|---|---|---|
| `MB_PRIMARY` / `color_action_primary` | `#1D5BB5` | the ONE filled action |
| `color_action_primary_hover` | `#174A96` | filled-primary hover / focus |
| `MB_DARK` / `color_action_primary_strong` | `#0F2D6B` | nav rail bg · metric numerals · primary pressed |
| `MB_ACCENT` / `color_rail_active_accent` | `#0EA5E9` | rail active accent bar |
| `color_action_outline` | `#A9C3E8` | secondary (outlined) button border |
| `color_content_wash` | `#F7F9FC` | content-area wash (white cards float on it) |
| `color_chip_bg` / `MB_LIGHT_BG` | `#F0F6FF` | chip / pill fill |
| `MB_BORDER` / `color_border` | `#DBEAFE` | card / hairline border |
| `color_text` / `MB_TEXT` | `#0F172A` | body text |
| `color_muted` | `#475569` | muted captions (AA-safe on white AND wash) |
| `color_on_action_muted` | `#D6E2F5` | supporting text on a gradient hero (AA on BOTH endpoints) |
| `color_rail_text` / `color_rail_text_active` | `#BFCBE4` / `#FFFFFF` | rail label at rest / active |
| `color_status_healthy` · `_warning` · `_failed` | `#15803D` · `#B45309` · `#DC2626` | solid verdict **icon-disc** fills |
| healthy tint / line / on-tint | `#E8F3EC` / `#BFDCCB` / `#14532D` | healthy band + pill |
| warning tint / line / on-tint | `#F9F0E2` / `#E7CDA8` / `#7A3E07` | warning band + pill |
| failed tint / line / on-tint | `#FDECEC` / `#F3C1C1` / `#7F1D1D` | failed band + pill |

### Spacing (`space_*`, px): 4 · 8 · 12 · 16 · 24 · 32 &nbsp;·&nbsp; Radius (`radius_*`): sm 8 · md 10 · lg 12
### Type ramp (`type_*`, px): caption 12 · body 13 · emphasis 14 · section 16 · title 20 · metric 26

## Components — inventory & usage (`src/ui_flet/components.py`)
| Factory | Use for | Rules |
|---|---|---|
| `page_header(title, subtitle=None, trailing=None)` | slim top-of-screen block | white/transparent, NO gradient/card; `trailing` = a `district_chip` or one action |
| `HealthVerdictBanner(verdict, headline=, detail=, trailing=None)` | the **verdict band** | toned tint + 1px line + solid icon disc + deep on-tint text; `trailing` = the ONE fix action / a link |
| `metric_tile(label, value)` | a count / status tile | navy `type_metric` numeral over an uppercased muted `type_caption` label |
| `primary_button(...)` | the **one** filled action | max ONE per screen; `disabled_bgcolor` carries a gated fill |
| `secondary_button(...)` | supporting actions | **outlined** (white bg, soft-blue border, blue text) — many allowed |
| `text_button(...)` | tertiary / dismiss | MB_PRIMARY text; `color` overridable for coloured grounds |
| `card(content, gradient=None, ...)` | a surface | white `radius_lg` + 1dp shadow; `gradient` = the LAUNCH PAGE hero only (0038, exclusive since S6) |
| `district_chip(label)` | district identity | rounded `color_chip_bg` pill in the header right-slot |
| `origin_badge(label)` | file provenance ("Added on this computer") | same pill body as `district_chip` via the private `_chip`, NEUTRAL computer glyph — never a district-identity or status claim (0044 S2) |
| `check_row(label, *, value, on_toggle)` | a tick-list row (entities, grades), and a **disclosure** that reveals a block of copy | `ft.Checkbox` with token `active_color`, `on_change` adapted to `on_toggle(bool)`; the ONE checkbox spelling (0044 S3). Used for Setup's gMSA disclosure (0049 S-4) in preference to the raw `ft.Switch` the seasonal-window section next to it predates the factory with — the two co-exist in that file, and this rule is the one that decides new work |
| `inflight_row(text)` | "working…" caption beside a spinner | 18dp ring + `type_body` caption; shared by Setup's schedule/SFTP/creator gate (0044 S3) |
| `status_pill(label, status)` | a compact status marker | toned per `Verdict`; icon + text (never colour-alone) |
| `FileChip` · `run_table` · `ErrorCard` | file chip · run table · never-crash error surface | unchanged intent |

*(`list_scope_row` — the 0038 S5 "Show all districts" row — was **deleted** on 2026-08-04 with the
rule it served; see rule 9. `section_label` retired at S7 with slim Home's tile row.)*

*(`ErrorCard`'s DETAIL text is `selectable=True` (plan 0047) — an admin may have to relay a Windows
error code off a locked-down server, and a screenshot of a code is a transcription error waiting to
happen. The HEADLINE stays unselectable: it is a label, not a value. One word in the factory, so
every `ErrorCard` call site inherits it.)*

**The one-primary rule is a review gate:** a screen with two `primary_button`s is a bug — demote the
weaker one to `secondary_button`. (Settings is a stack of independent SECTIONS, each with at most one
filled action — folders, schedule, delivery; a new section rides those rather than adding a fourth.)

**Gradient (`hero_gradient`) — the LAUNCH PAGE (`screens/identity.py`) is its home, and its ONLY
one.** Reallocated there from the first-run onboarding hero by plan 0038 (S4a) and made exclusive by
**S6**, which retired `screens/onboarding.py` (Home hosts the setup wizard itself now) and dropped
the gradient from `shell.build_placeholder`. The gradient marks the one moment the app is not yet
itself: before the rail exists. Every surface behind the rail leads with `page_header`. Text on the
gradient uses `color_on_action` / `color_on_action_muted` — both AA-gated against BOTH gradient
endpoints, because a translucent white is a composite the contrast function cannot evaluate and would
therefore be an ungated painted pair (the placeholder's old sub-line was exactly that, and went with
its gradient).

**Every surface centres its reading column (2026-08-05).** The launch page centres its
`GATE_WIDTH` column on both axes (`shell._gate_frame`, 2026-08-04 — no rail, so nothing to anchor
to), and since 2026-08-05 the app body's ~960px reading cap centres horizontally in the content
area too (owner decision, superseding 0032 Tier-1 #5's left-anchor: on a maximised window the
column hugged the rail and left a huge dead right margin). On a narrow window the cap shrinks to
the viewport and centring is a no-op: the capped cell is a LOOSE flexible Row child
(`shell.centred_cap`, `expand` + `expand_loose`), because a plain `width=` in a Row is never
clamped (DSYNC-118: the Setup wizard's right edge was cut off at 1024x768). Pre-shell windows
(grant, machine setup) use `components.pre_shell_frame`: the copy scrolls and the way out is a
pinned footer, never clipped. The launch page's
cards additionally STRETCH to their column width — one form, centred, with the field and the
single filled primary running its full width. Two Flet 0.85.3 facts make all of this work and are
recorded in `docs/FLET_1.0_CONVENTIONS.md`: a scrollable `Column` honours `alignment` (main axis)
but NOT `horizontal_alignment`, so cross-axis centring comes from a `Row`; and a `TextField` with
`max_length` reserves its counter's sub-text row even when `counter` is blanked.

**The transition is CLOSED.** One product caller remains, by design. The only other reference is
`components.build_design_demo`, the dev-only `DISTRICTSYNC_UI_DEMO` gallery, which exercises the
factory rather than shipping a surface. A second gradient hero is now a review finding, not a
migration leftover.

**A first-run surface is calm text, not a hero.** The welcome line above Home's hosted wizard sits in
the muted caption tier (`type_emphasis` / `color_muted`), because the wizard's own step header owns
the title ramp and the moment is orientation, not arrival. It is also **state-aware** — an install
with run history is never greeted with "Welcome" (`home_status.welcome_band`).

## Accessibility
Every foreground/background pair the UI paints is enumerated in `tokens.UI_CONTRAST_PAIRS` and the
tokens test (`tests/test_ui_flet_tokens.py::test_every_ui_pair_clears_wcag_aa`) asserts each clears
**WCAG AA (≥ 4.5:1)** at authoring time — a palette tweak that breaks legibility fails the build, not
a user's eyes. Every verdict band/pill carries an icon **and** words, so a status is never
communicated by colour alone. Direction B pairs all clear comfortably (deep-on-tint 7.4–8.8:1, rail
label 8.0:1, navy numerals on white 13.1:1).

## Flet 0.85.3 mapping (see `docs/FLET_1.0_CONVENTIONS.md` — READ FIRST)
- Buttons: `primary` → `ft.FilledButton` (label = `content`, per-state `bgcolor` map);
  `secondary` → `ft.OutlinedButton` (per-state `side`/`overlay_color` maps); `text` → `ft.TextButton`.
- Band/tile/chip/pill → `ft.Container` (`bgcolor` + `ft.Border` + `border_radius` + `ft.BoxShadow`),
  the disc a fixed-size circular `Container` holding an `ft.Icon`.
- Padding/border via the dataclasses `ft.Padding` / `ft.Border` / `ft.BorderSide` (the 0.2x
  `ft.padding.*` / `ft.border.*` helpers are gone). `ft.TextStyle(letter_spacing=)` for caps tracking
  (no `font-variant-numeric` on 0.85.3 — tabular numerals are approximated via tight tracking).

## How to build UI here
1. **Build via `components.py` factories** — never hand-roll a control. If a screen needs a shape the
   inventory lacks, add the factory here (and a token if it needs a new hex/size), then use it.
2. **Tokens are the only hex/size source** — no inline `#RRGGBB` or px literal in a screen or a
   factory call. Adding a style = add a token + (if needed) a factory, first.
3. **One filled primary per screen; lead with the verdict band; use toned bands, not saturated fills.**
4. **Definition of done for a UI slice:** render-smoke green (`tests/test_ui_flet_render_smoke.py`) +
   the contrast test green + no new `ft.Dropdown(on_change=)` / `FilledButton(text=)` / inline styles.
   The `districtsync-design` skill (`.claude/skills/districtsync-design/`) is the enforcement
   companion — it loads on any `src/ui_flet` change and points back here.
