# Decisions

An entry here for everything the specification did not settle, with the date and
who decided. Working assumptions about the *school* live in `ARCHITECTURE.md`
§14 instead; when one of those is confirmed or overturned it moves here.

Answers to the open questions of §13 belong here too, as they arrive.

---

## Milestone 1 — skeleton (2026-10-20)

### D1 — CI runs on GitHub Actions

*Decided by the client, 2026-10-20.*

ARCHITECTURE.md requires CI but names no provider, and the repository had no
remote. `.github/workflows/ci.yml` runs on every push and pull request with
three jobs: `api` (ruff, migrations against an empty database, pytest against a
real Postgres 16 service), `web` (lint, typecheck, build), and `compose` (brings
the full stack up and exercises the milestone's done-when criteria through
Caddy).

**To reverse:** the jobs are ordinary shell steps; porting to GitLab CI or
Woodpecker is a translation of the YAML, not a rework.

### D2 — Python dependencies managed with `uv`, lockfile committed

*Decided by the client, 2026-10-20.*

`api/pyproject.toml` plus a committed `api/uv.lock`. CI installs with
`uv sync --frozen`, and the Docker images use the same lockfile, so a CI run, a
developer's machine and production resolve to identical versions.

**To reverse:** `uv export --format requirements-txt` produces a pinned
`requirements.txt` for a pip-based toolchain at any time.

### D3 — Report card photographs moved to `docs/report-card/`

*Decided by the client, 2026-10-20.*

The photographs were at `report-card/*.HEIC` in the repository root, while
ARCHITECTURE.md §3 and §9 refer to `docs/report-card/*.jpg`. The four files were
moved to `docs/report-card/`, and JPG renditions were committed alongside the
HEIC originals, so the paths in the specification resolve and the images open in
a browser. Originals retained — they are the reference for the PDF in
milestone 11 and are the highest-fidelity copy available.

### D4 — The repository lives on GitHub

*Updated 2026-10-20: the remote was added by the client during milestone 3.*

No git repository existed at the start. "CI runs lint and tests on every push"
needs one, so `git init` was run on the project root.

The remote is now `github.com/Dheelyte/results-portal`, which settles the
question this entry originally left open and confirms D1's choice of GitHub
Actions. The workflow runs on the first push.

**Still open:** who owns the account long term, and whether the repository
moves to an HSD or school-owned organisation at handover. That is adjacent to
the hosting and data-protection questions in §13's project-level list — the
repository holds no pupil data, but it does hold the deployment configuration.

### D5 — Structured JSON logs via the standard library, not `structlog`

ARCHITECTURE.md §11 requires structured JSON logs to stdout but names no
library. `api/src/app/logging.py` is a ~40-line `logging.Formatter` that emits
one JSON object per line. It adds no dependency, and it is explicit about which
fields are serialised — which matters, because CLAUDE.md forbids a score, a
narrative passage, a token or a pupil's identity ever reaching a log.

**To reverse:** adopting `structlog` later is a change to one module;
`configure_logging()` is the only entry point and every caller uses
`logging.getLogger(__name__)`.

### D6 — `pydantic-settings` added as a dependency

The only runtime dependency not already named in ARCHITECTURE.md §2. §11
requires all configuration to come from environment variables, and
`pydantic-settings` is the Pydantic-v2 way to do that with validation. It is
maintained by the Pydantic authors and is the conventional companion to a
dependency the specification already mandates.

Raised under CLAUDE.md rule 7 rather than added silently. Say the word if you
would rather read `os.environ` directly.

### D7 — Alembic conventions

- **The database URL comes from `app.config.settings`, not `alembic.ini`.** §11
  forbids secrets in the repository, and `alembic.ini` is committed.
- **Sequential, explicit revision ids** (`0001_baseline`, `0002_…`) with
  `file_template = %%(rev)s_%%(slug)s`. This is a single-branch repository;
  readable history beats collision resistance. Pass `--rev-id 0002` when
  creating the next revision.
- **`compare_type` and `compare_server_default` are on from the first
  revision**, so milestone 3's autogenerate notices a changed `numeric(5,2)` or
  a changed `DEFAULT` instead of skipping it silently.
- **A URL already set on the Alembic `Config` wins over settings.** `env.py`
  fills in `sqlalchemy.url` from settings only when the caller has not supplied
  one. Overriding unconditionally would send a migration aimed at a throwaway
  test database — or at a restored backup — silently at the development
  database instead. The migration tests depend on this, and caught it.
- **Migrations never run at container start** (§11). `alembic upgrade head`
  stays an explicit step in both development and deployment.
- `alembic/versions/0001_baseline.py` creates nothing. It establishes the chain
  and the `alembic_version` table; the schema of §4 arrives in milestone 3.

### D8 — Networking and exposed ports

> **Superseded in part by D13**, which moved the API onto its own hostname.
> The port and exposure decisions below still stand; the path-based routing
> described here does not.

Caddy publishes `8080:8080` in development — port 80 needs root and commonly
collides, and matching the port inside and out keeps the `Host` header's port
identical to the site address in the Caddyfile.

`api`, `web` and `postgres` are additionally published on `127.0.0.1` (8000,
3000, 5432) for direct access while developing. Loopback only, and
`docker-compose.prod.yml` removes all three — in production Caddy is the only
way in.

The OpenAPI routes are **development only**: absent from `Caddyfile.prod`, and
FastAPI sets `docs_url=None` when `APP_ENV=production`. Closed at both layers.

### D9 — `/readyz` fails with a body that names no connection detail

A readiness endpoint is normally unauthenticated, so its failure response is
effectively public. It returns `503 {"status": "not_ready", "database":
"unreachable"}` and nothing else — no host, user, password, port, driver or
exception text. `db.check_database()` returns a boolean rather than raising, so
no driver message can reach a response body through an unhandled exception. The
detail is logged server-side at `warning`.

This extends CLAUDE.md's "never log or expose" rule to infrastructure detail,
which the rule does not name explicitly but is the same class of leak.

Both halves are tested, and the `compose` CI job re-checks the body after
stopping Postgres for real.

### D10 — Web stack pinned

Node 22 (active LTS), Next 15.1, React 19, TypeScript 5.7, Tailwind v4 — the
current defaults for a new Next 15 App Router project, which is what
ARCHITECTURE.md §2 asks for. Exact versions in `web/package.json`, resolved
through a committed `package-lock.json`.

`next.config.ts` sets `output: "standalone"` so the production image ships a
self-contained server, and `poweredByHeader: false`.

Tailwind is pinned to an exact version for both `tailwindcss` and
`@tailwindcss/postcss`, not a caret range. Tailwind v4's work is done by a
native `@tailwindcss/oxide` binary whose ABI tracks the release: pinning the
plugin at 4.0.0 while npm floated oxide to 4.3.3 broke every CSS build with
`Missing field 'negated' on ScannerOptions.sources`. Bump the two together.

**Operational note.** `node_modules` lives in a named volume so the host needs
no Node installed. Rebuilding the image does *not* refresh that volume, so
after a change to `web/package.json`:

```bash
docker compose rm -sf web
docker volume rm results-portal_web_node_modules results-portal_web_next_cache
docker compose up -d --wait web
```

### D11 — `.env.example` carries milestone-1 keys only

§11 says `.env.example` lists every key. It lists every key *in use*: app
environment, log level, database, the web app's two origins, and Caddy's site
address. Auth secrets arrive with milestone 2, object storage with milestone 11,
Sentry with milestone 13 — each milestone adds its own keys here as it lands.
Listing keys for features that do not exist invites someone to configure a
setting nothing reads.

### D12 — Directory skeleton created ahead of its milestones

`api/src/app/{schemas,services,auth,authz,seed}`, `api/src/app/pdf/templates`
and `web/components` exist with a `.gitkeep` and nothing else. They are the
layout of ARCHITECTURE.md §3, present so that CLAUDE.md rule 2 ("business rules
live in `api/src/app/services/`") is visible from the first commit rather than
discovered in milestone 5. No stub code was written into them.

`api/src/app/models/` contains only the declarative `Base`, which Alembic needs
as an autogenerate target. It defines no tables — those are milestone 3's, and
milestone 3 is blocked on B1–B3.

---

## Milestone 0 — blocking questions (2026-10-20)

All four decided by the client, 2026-10-20.

### B2 — The head teacher and the admin are two distinct roles

The head teacher approves results. A separate admin holds a portal-wide
overview. They are not the same person.

**Consequences.** §1.6's workflow stands unchanged: approve (head teacher) and
publish (admin) remain two steps, which preserves the audit trail that §4.9
depends on. `users.role` stays the single-value enum of §4.1 —
`('admin','head_teacher','teacher','parent')` — and milestone 2 can build the
users table as specified. The §5.2 matrix needs no change.

**Fallback, should one person ever need both:** issue two accounts rather than
widen `role` to a set. Recorded here so it is a known answer rather than a
rediscovered problem.

### B1 — The narrative is split between class teacher and specialist

The specialist teacher writes the curriculum-area narrative for their own
subject. The class teacher writes every other curriculum area, and all of
sections B through J.

**Consequences.** §5.2's single "Write narrative sections" row has been split
into three, and the scope resolver for narrative entries now has two paths
rather than one: a class-teacher scope over the pupils of their class, and a
subject-teacher scope over the pupils they teach for one section.

Sections B–J (Work/Study Habits, Attendance/Tardiness, Attitude, Classroom
Behaviour, Outside Behaviour, Character Development, Peer Relations, Personal
Development, Performance) are behavioural, not subject-bound, and stay entirely
with the class teacher.

**Still open, needed by milestone 3.** Two pieces of this are not yet settled
and the `narrative_sections` table cannot be finalised without them:

1. **Which of the seven curriculum areas are specialist-taught?** The seven are
   English Language Arts, Mathematics, Science, Social Studies, Computer
   Skills, Art & Music, Physical Education. Computer Skills, Art & Music and
   Physical Education are the likely three, but Science may also be specialist
   at this school.
2. **How does a curriculum area map to a scored subject?** §1.4 notes the two
   lists differ. "Computer Skills" maps cleanly to the scored subject
   "Computer", and "Physical Education" to "Physical/Health Education", but
   **"Art & Music" spans "Creative Art" and no music subject exists in the
   scored list at all.** Whoever teaches music, if anyone, has no class-subject
   to hang authorship on.

The likely schema answer is a nullable `narrative_sections.subject_id`: when
set, the teacher assigned to that class-subject writes the section; when null,
the class teacher does. That is a data-model change and so is **not** being
made until asked (CLAUDE.md rule 7).

**Workload note.** This redistributes the §8.2 load rather than reducing it. A
class teacher drops from sixteen passages per pupil to roughly thirteen, but
a specialist who teaches every class now writes one passage for **every pupil
in the school** — around 500 — against a class teacher's 30 × 14. Worth putting
to the school alongside N7 (all sixteen sections, or a reduced set?).

### B3 — No import of earlier terms

Earlier terms will not be loaded into the system.

**Consequences.** No historical-import milestone and no import CSV format —
this removes work rather than adding it. The second-half sheet's *1st Term
Ave.*, *2nd Term Ave.* and *Annual Scores (Ave.)* columns will have no data in
the first year; §9 already requires that a cumulative column be omitted when
the pupil has no results for that term, rather than printed empty or
zero-filled, so no change is needed to carry this.

This is also what makes assumption A1 cheap to reverse, and the two reinforce
each other.

**Still open, now low-stakes:** which term is go-live. With no import it no
longer changes the data model — only which columns appear on the first cards
printed, and that is already conditional.

### A11 — Same-origin at `/api/*` — ❌ **REVERSED the same day. See D13.**

*Moved here from ARCHITECTURE.md §14, where it was a working assumption.*

The original decision: the API is served through Caddy on the same origin as
the web application, so the application carries no CORS configuration.

**This was reversed hours later**, before any auth code was written, in favour
of a dedicated `api.*` subdomain. The entry is kept rather than deleted so the
reversal is visible: §14 had priced A11 at *Low now, Medium after milestone 2*
precisely because this kind of change gets expensive once the refresh cookie
exists, and that pricing is what made catching it early worth the five files
it cost.

The replacement is **D13**.

---

## Milestone 0 continued — onboarding, configurability, topology (2026-10-20)

All decided by the client, 2026-10-20.

### N8 — Pupils, users and subjects are onboarded manually in the platform

There is no external source to import from and no CSV format. The admin enters
pupils, staff, parent accounts and subjects through the platform, and sets the
active term there too.

**Consequences.**

- `POST /pupils/import` is struck from §7. It is descoped, not impossible — if
  typing proves painful the endpoint can return, and that is a product call.
- Milestone 5's admin screens carry more weight than the spec implied: they are
  now the *only* way data enters the system, so their quality decides whether
  setup is tolerable.
- The admission-number question behind N8 dissolves: the platform assigns them,
  so uniqueness is enforced by the `UNIQUE (school_id, admission_number)`
  constraint of §4.1 rather than hoped for.

**Raised, not blocking.** Roughly 500 pupils, 450 parent accounts and 30 staff
is on the order of a thousand records — a day or two of typing before go-live.
Worth scheduling deliberately rather than discovering the week before.

### D14 — Nothing in the configurable set is hardcoded

> "Students and the portal users will be onboarded through the platform by
> manually entering their details. Subjects will also be created through the
> platform and they can be flagged as a special subject. The active term will
> also be determined on the platform. All these details and similar ones should
> not be hardcoded."

**The rule, as I am applying it.** *Seeded* initial data is fine — the school
should not meet a blank screen on day one — but every seeded value must be
editable in the platform afterwards, and none may be a compiled-in constant
that drives behaviour.

So these still ship as **seed rows**, exactly as the spec says:

- §1.5's subject list, with English as a group over five sub-subjects
- §1.3's seven grade bands
- §4.6's sixteen narrative sections

And none of these may exist anywhere in the codebase:

- a `CURRENT_TERM` constant — the active term is `terms.is_current`, set by an
  admin (§4.2 already has the column)
- a hardcoded set of specialist subjects — a flag on the row, set by an admin
- an enum or literal list of subject names
- a grade-band table in Python — `grading_scales` and `grade_bands` are rows
  (§4.5), and they are versioned precisely so the school can change them

This generalises what the spec already wanted in places (§1.5 "admin-editable",
§4.5 versioned scales, marks obtainable as configuration) into a standing rule,
so it stops being a series of local judgement calls.

**Where it binds hardest:** the seed module. Seeding must be idempotent and
must never *re-assert* a value the school has since edited.

### D15 — Narrative sections carry their own teacher assignment

Settling the sub-question left open by B1.

§1.4 notes that the seven narrative curriculum areas are **not** the same list
as the eighteen scored subjects. Rather than map between them, the two lists
stay unconnected: `narrative_sections` get their own per-class teacher
assignment, which an admin sets.

**Why this over linking to a scored subject.** The mapping does not exist
cleanly. "Computer Skills" → *Computer* and "Physical Education" →
*Physical/Health Education* both work, but **"Art & Music" has no counterpart**
— the scored list has *Creative Art* and no music subject at all. A link-based
design needs an answer for that case; an assignment-based one does not, because
the admin simply picks whoever writes it.

It is also the answer most consistent with D14: who writes what is data the
school edits, not a structure baked into the schema.

**Consequence for §5.2.** The single "Write narrative sections" row became
three: behavioural sections B–J and non-specialist curriculum areas to the
class teacher, specialist curriculum areas to the assigned teacher. Already
applied.

**Built in milestone 3**, with the rest of the schema.

### A9 — Confirmed: 300–600 pupils

*Moved here from ARCHITECTURE.md §14.*

The school's roll is in the range §0 assumes. The single-host design — one
FastAPI process, one Postgres, no queue, no cache, PDFs generated on demand —
is correct and needs no revisiting. §14 had this at **High** cost to reverse
because everything in §0 follows from it; it is now settled.

### D13 — The API has its own subdomain, sharing a parent domain

**Replaces A11**, which was confirmed as same-origin earlier the same day and
reversed before any auth code existed.

The API is served from `api.<domain>`; the web app from `<domain>` (or
`portal.<domain>`). **Both must sit under the same registrable domain.**

**Why the same-parent-domain constraint matters.** Requests from the web app to
the API are then cross-**origin** but still same-**site**, because `SameSite`
compares registrable domains rather than origins. That means the refresh-token
cookie of §5.1 keeps `SameSite=Lax` and the CSRF protection it provides. Put
the two on unrelated domains and every request becomes cross-site, forcing
`SameSite=None; Secure` — which removes that protection, needs explicit CSRF
tokens, and runs into Safari's ITP.

**What this costs, applied in milestone 1:**

- `Caddyfile` — two site blocks keyed on hostname instead of one keyed on path.
  Caddy now listens on 8080 inside the container as well as out, so the `Host`
  header's port matches the site address exactly.
- `Caddyfile.prod` — `API_DOMAIN` and `WEB_DOMAIN` replace `SITE_ADDRESS`;
  Caddy provisions TLS for both.
- `.env.example` — `PUBLIC_WEB_ORIGIN`, `NEXT_PUBLIC_API_URL`, `API_DOMAIN`,
  `WEB_DOMAIN` added.
- `docker-compose*.yml`, `web/app/page.tsx`, `.github/workflows/ci.yml`.
- `/healthz` and `/readyz` now answer on the **API host only**. CI asserts that
  the web host returns 404 for them, so a regression to same-origin routing
  cannot pass silently.

**Development.** `api.localhost:8080` and `localhost:8080`, both through Caddy.
`*.localhost` resolves to loopback without an `/etc/hosts` entry on most
systems; CI pins it explicitly because runner images vary.

**One caveat, stated because it will otherwise confuse someone.** Browsers may
treat `localhost` as a public suffix, which would make `localhost` ↔
`api.localhost` **cross-site in development while production is same-site**.
That errs safe — anything working in dev works in production — but it can
produce dev-only cookie puzzles. For an exact mirror, add to `/etc/hosts`:

```
127.0.0.1  portal.sshms.test  api.sshms.test
```

and set the origin variables to match. Worth doing when the cookie work starts
in milestone 2, not before.

### D16 — Three dependencies approved

- **`argon2-cffi`** — Argon2id password hashing, named in §5.1.
- **`pyjwt`** — access-token encode and decode, named in §5.1.
- **`pydantic-settings`** — environment configuration, shipped in milestone 1
  and approved retroactively (supersedes the open question in D6).

All three raised under CLAUDE.md rule 7 before use.

---

## Milestone 2 — auth (2026-10-20)

### D17 — `refresh_tokens` is a new table, not in §4

§5.1 requires refresh tokens to be opaque, hashed at rest, rotated on use,
and to have reuse detected. §4 specifies no table for them.

```
refresh_tokens(id, school_id, user_id, token_hash, family_id,
               issued_at, expires_at, revoked_at, replaced_by)
```

**`family_id`** groups every token descended from one login. Rotation issues a
successor in the same family and marks the predecessor revoked, linking them
through `replaced_by`. Presenting a token that is already revoked means the
chain has leaked, so the **entire family** is revoked rather than just that
token.

That logs out the legitimate user as well as the attacker. This is the
intended outcome: the honest user signs in again, and the stolen token is
worthless. Revoking only the replayed token would leave the attacker's
successor working.

**Why the refresh token is opaque while the access token is a JWT.** A JWT
cannot be withdrawn before it expires. Thirty minutes of that is tolerable;
thirty days is not. The refresh token means nothing without its row, so
revocation takes effect immediately.

**Why SHA-256 rather than Argon2 for the token hash.** The token is 256 bits of
system-generated randomness, so there is no low-entropy guess space for a slow
hash to defend — it would only tax every refresh. Passwords are the opposite
case, which is why they use Argon2id.

### D18 — `audit_log` pulled forward from milestone 3

§4.9 requires a row for **every failed login** and every account creation.
Those are milestone 2 events, so building auth without the table would mean
shipping a known gap and backfilling nothing. Milestone 3 now creates the rest
of §4 and not this.

`services/audit.py` is the only writer, and it scrubs a list of forbidden keys
from `before`/`after` before the row is built. CLAUDE.md forbids tokens and
password hashes in logs; `audit_log` is as much a log as stdout is. The key is
kept and the value replaced, so "the password changed" stays legible while the
value never appears.

### D19 — UUID v7 implemented rather than taken as a dependency

§4 asks for UUID v7 primary keys. Python 3.12's `uuid` module stops at version
5, and native `uuidv7()` arrives in Postgres 18, not the 16 this project runs.

`app/models/ids.py` implements RFC 9562 §5.7 in about twenty lines rather than
adding a package for one function (CLAUDE.md rule 7). A v7 value begins with a
millisecond timestamp, so rows inserted together sort together and index pages
stay dense where random v4 keys would scatter inserts.

Tested against the specification: version nibble, variant bits, embedded
timestamp, uniqueness over 10,000 values, and ordering across milliseconds.

### D20 — The access token carries `must_change_password`

So the §5.1 gate can be enforced without a database read on every request.

`CurrentUser` admits a user who still owes a password change; `ActiveUser`
refuses them with **409**, not 403 — nothing is forbidden, the account is in a
state the user can resolve. `/auth/change-password` depends on `CurrentUser`,
or there would be no way out of the gate.

The user row is still loaded on every request, so a deactivated account stops
working immediately rather than when its access token expires.

### D21 — Login failures are deliberately indistinguishable

An unknown identifier, a wrong password and a deactivated account all return
the same 401 with the same body. Distinguishing them turns the login form into
an account-enumeration oracle, and at this school the identifier is often a
parent's phone number, which is guessable.

A locked account returns **423 Locked**, which does reveal that the account
exists. That is a deliberate trade: a parent who cannot get in needs to know
why, and the lock is reachable by anyone willing to make five wrong guesses
anyway.

`decode_access_token` collapses every failure — expired, bad signature, wrong
token type, malformed — to one exception with one message, for the same reason.

### D22 — Password rules: a length floor and nothing else

§5.1 sets no password policy. Ten characters minimum, no composition rules.
Complexity requirements mostly produce `Password1!`, and this system's users
are teachers and parents on phones. The temporary-password alphabet excludes
`O 0 l I 1 o` because those get read down a phone line (§5.1 has the admin
pass them on by SMS or WhatsApp).

Changing a password revokes every refresh token the user holds — a password
change is how someone responds to a suspected compromise, so leaving sessions
alive would defeat it.

### D23 — `JWT_SECRET` must be real in production

The API refuses to start when `APP_ENV=production` and the signing key is
either the development placeholder or shorter than 32 bytes (RFC 7518 §3.2 for
HMAC-SHA256). A weak signing key lets anyone mint an admin token, and failing
to boot is a far better outcome than running insecurely.

### D24 — `python -m app.bootstrap` creates the first admin

§5.1 says accounts are admin-created and never self-registered, which leaves
no way to create the *first* one. A command rather than an endpoint: an
unauthenticated "create an admin" route is a back door however carefully
guarded. It refuses to run once an admin exists, takes every value from the
caller rather than seeding constants (§2.3), and prints the temporary password
once to stdout — not through the logger, which goes wherever logs go.

### D25 — The OpenAPI schema and the generated client are committed

`api/openapi.json` and `web/lib/api/schema.d.ts` are both in the repository,
and CI regenerates both and fails on any difference. An API change then shows
up in review as a schema diff, and a forgotten regeneration is caught by the
build rather than by a type error weeks later.

### D26 — Test fixtures truncate rather than roll back

The auth rules commit deliberately: a failed login must persist its attempt
counter even though the request fails. A harness that wrapped each test in a
rolled-back transaction would hide exactly that behaviour, so the integration
fixtures `TRUNCATE` between tests instead.

The suite runs on one event loop (`asyncio_default_test_loop_scope = "session"`)
because the application's engine is built at import time and pools connections;
a loop per test hands a later test a connection bound to a closed loop.

---

## Milestone 3 — schema and seed (2026-10-20)

### D27 — The card has sixteen narrative sections, not seventeen

**A correction to the specification, found while seeding.**

ARCHITECTURE.md said "seventeen" in ten places and sized the teacher workload
at 510 passages for a class of 30. Its own enumerated list in §1.4 does not
support that:

- **A — Area of Curriculum:** English Language Arts, Mathematics, Science,
  Social Studies, Computer Skills, Art & Music, Physical Education — **7**
- **B through J:** Work/Study Habits, Attendance/Tardiness, Attitude,
  Classroom Behaviour, Outside Behaviour, Character Development, Peer
  Relations, Personal Development, Performance — **9**

7 + 9 = **16**. The photographs confirm it: "Area of Curriculum" is a group
heading with no ruled lines of its own, and the nine lettered sections B–J
each have three.

The brief says the photographs win wherever they disagree with the spec, so
sixteen it is. ARCHITECTURE.md, CARD-FINDINGS.md and the workload arithmetic
(510 → **480** per class of 30) have all been corrected.

**Why it mattered enough to chase.** R8 defines a pupil's narrative as complete
when every active section has a body, and R10 blocks class submission until
every pupil's narrative is complete. A hardcoded seventeen would have made
submission unreachable — the gate would never open, with no useful explanation.
As it happens nothing is hardcoded (§2.3): completeness counts active rows. The
count was only ever wrong in prose.

### D28 — R9's attendance invariant is enforced by two triggers

§4.7 requires `times_present + times_absent = terms.times_school_opened`,
enforced in the service layer *and* with a trigger so that no path can write a
bad row. Postgres cannot express a cross-table CHECK, so migration 0003 adds:

- **`attendance_bounds`** on `attendance_records` — rejects a row whose
  present + absent does not equal the term's opened count, or whose present
  exceeds it. A NULL `times_school_opened` means the admin has not set the
  term calendar yet, so there is nothing to check and the row is allowed.
- **`term_attendance_consistency`** on `terms` — the other direction. Changing
  `times_school_opened` after attendance exists would leave rows the first
  trigger forbids, so the change is refused with a count of how many records
  would stop adding up. *(Dropped by migration 0012; see D133.)*

The second trigger is not in the spec. Without it the invariant holds only for
new rows and rots quietly the first time an admin corrects the term calendar,
which is a normal thing to do.

A5 assumes the equality is exact. If the school allows a discrepancy, both
triggers relax in one migration.

### D29 — `subjects.is_specialist`, set in the platform

Per the client's instruction that subjects are created in the platform and
"can be flagged as a special subject". A boolean on `subjects`, not on
`class_subjects`: a subject is specialist school-wide, not per class.

A CHECK forbids a group heading from being specialist — a group holds no
scores and so has no teacher to be a specialist.

Which subjects carry the flag is the school's to set and change. The demo seed
starts Computer, Creative Art, Physical/Health Education and French as
specialist, purely so the §5.2 union case (a teacher who is class teacher of
one class and subject teacher in another) exists in development data.

### D30 — Seeding is idempotent and never re-asserts an edited value

`app/seed/reference.py` creates the subject tree, the card's grade bands and
the narrative sections **only when absent**. It never updates an existing row.

This is §2.3 in practice: seeded values are starting points the school owns.
Re-running the seed after an admin has renamed a subject or moved a grade
boundary must not quietly undo their work, and a seed that upserts would do
exactly that on the next deploy.

`app/seed/demo.py` is separate and refuses to run against a database that
already holds pupils.

---

## Milestone 4 — authorization (2026-10-21)

### D31 — Authorization is split into visibility and capability

`authz/scope.py` answers *which rows may this caller see*; `authz/policy.py`
answers *may this caller perform this action*. Two modules because the two
questions genuinely differ, and conflating them produces the wrong answer in
both directions.

An admin sees every class-subject — they assign the teachers — and may not
enter a single score against one. A head teacher sees every class in order to
review it and writes no narrative. A parent sees two pupils and may do almost
nothing with them.

§5.2 also wants the two to *fail differently*. A capability denial is a 403.
A row outside scope is a **404**, because a 403 confirms the row exists:

> "A subject teacher hitting another class's results must get a 404."

Scope functions therefore return a `Select` rather than a boolean, so a router
builds its query from a filtered statement and cannot produce a 403 by
accident.

### D32 — Teacher scope comes from the tables, never from `users.role`

The §5.2 matrix has separate columns for "class teacher" and "subject
teacher". Neither is a role: both are `UserRole.TEACHER`. What separates them
is a row in `class_teachers` or in `teaching_assignments`, and one teacher is
routinely both in different classes.

So the scoped checks take the database, and `class_ids_taught_by` is a union
of the two routes. The specification calls this out by name — "class teacher
of 4A and subject teacher of French in 5B gets the union of both scopes,
nothing wider" — and it is asserted directly.

The distinction has teeth:

- **Score entry** is per *class-subject*. Being class teacher of 4A does not
  grant 4A Computer; that belongs to whoever is assigned to teach it.
- **Attendance, growth and submission** are per *class*, and only for the
  class teacher. A specialist who teaches the class does not record its
  attendance.

### D33 — The matrix is data, and every cell is asserted

`policy.ROLE_ACTIONS` is a table of role to permitted actions, shaped to read
against §5.2 side by side. The test suite parametrises 4 roles × 14 actions
and asserts all 56 cells, so a cell cannot go untested by omission — and a
further test fails if an `Action` is added without a row in the expectation
table.

The pure cells live in `tests/unit/`: `policy.can` reads a role and an active
flag and touches no database. The scoped half needs real rows and stays in
`tests/integration/`.

### D34 — A test enforces "no router composes a raw select()"

§5.2 says it; `tests/unit/test_no_raw_tenant_queries.py` checks it, by walking
the AST of every module under `routers/` for a `select()` against a
tenant-scoped model.

A convention nobody checks lasts until the first busy afternoon, and the
failure mode here — one router that forgets `school_id` — is precisely how a
school portal leaks another family's results. The guard was verified by
planting a violating router and watching it fail; a scan that passes
vacuously is worse than no scan.

A companion test fails if a new tenant table is added without being listed, so
the scan's coverage cannot quietly shrink.

### D35 — Test cleanup uses DELETE, not TRUNCATE

Measured, not assumed. Across this schema `TRUNCATE ... CASCADE` costs about
**650ms** per call — it rewrites each table's file and fsyncs — against about
**19ms** for a DELETE over the same, nearly always empty, tables. At one call
per test that was the difference between a three-minute suite and a
one-minute one.

The delete order is derived from `Base.metadata.sorted_tables` reversed, so a
table added in a later milestone is cleaned without anyone remembering to add
it to a list.

This does not revisit D26: cleanup is still between tests rather than a
rolled-back transaction, because the auth rules commit on purpose.

---

# Milestone 5 — admin setup

### D36 — Creating a term creates both of its assessment periods

`POST /terms` inserts the term **and** a row for each half, with no dates.

§1.1 states the two halves as a fact about the domain rather than an option:
"each term has two assessment periods … this is the single most important
structural fact about this system". Treating them as something an admin might
forget to add allows a state where a teacher opens their class and has nowhere
to enter scores — a state nothing else in the system would notice.

`POST /terms/{id}/assessment-periods` is therefore an **upsert keyed on
`half`**, not a plain insert: both rows already exist, so the only thing the
call can mean is "these are the dates". It answers 201 if it had to create a
row and 200 if it updated one, so the response is still honest.

Cost to reverse: low. Deleting the two rows and making the POST a plain insert
is a few lines, and nothing stores anything against an empty period.

### D37 — Endpoints added beyond §7's list

§7 was written before B1 was answered and before §1.5's editability
requirement was reconciled with it. Six verbs were missing. Each is recorded
here rather than quietly added, per rule 9.

| Endpoint | Why it has to exist |
|---|---|
| `POST /sessions/{id}/current` | §2.3 requires the active session to be set in the platform, never derived from the clock. Something has to set it. |
| `POST /terms/{id}/current` | The same, for the active term. |
| `PATCH /terms/{id}` | `times_school_opened` is R9's denominator and is rarely known on the day a term is created. |
| `PATCH /subjects/{id}` | §1.5: "the list must be admin-editable and the display order must be configurable". The card leaves blank rows for additions. |
| `PUT /pupils/{id}/enrollment` | §7 assumed enrolment always happened with pupil creation. A roll typed in before the classes were settled needs placing, and pupils change class mid-year. |
| `POST /grading-scales/{id}/activate` | Switching between versions is the point of versioning them (§4.5), and answering N1 means saying "use this one from now on". |
| `GET/PUT /classes/{id}/narrative-assignments` | B1 as settled in D15 needs an admin surface. §7 predates that answer. |

§7 has been amended to list them.

### D38 — Exactly one current session and one current term, enforced in the service

Promoting one demotes every other, in the same transaction.

`scope.current_session_id` resolves the current session with `LIMIT 1`. Two
current rows would not raise anything — they would silently pick one, and half
the portal would scope itself to the wrong year. The same applies to the
current term.

**Why the service and not a partial unique index.** An index of the form
`UNIQUE (school_id) WHERE is_current` would reject the intermediate state
inside the promotion, where the old and new row are briefly both current.
Doing it in one `UPDATE … WHERE id != :new` followed by the promotion avoids
that without needing deferred constraints. Enforced by
`test_only_one_session_is_ever_current` and its term counterpart.

A belt-and-braces index remains available if the school ever edits rows
outside the application. Not added: nothing writes to this database but the
application, and rule 3 makes every schema change a migration.

**Related:** making a session current also demotes any current term in another
session, because two pointers that disagree scope the portal to neither. A
term outside the current session cannot be made current at all — that is a
409, so moving the school into another year stays a deliberate act.

### D39 — Coherence rules on dates

Three refusals, each because the alternative is a report card nobody can
explain:

- A session or term must start before it ends.
- A term must fall inside its session.
- A half term's window must fall inside its term, and a term's dates cannot be
  narrowed so that they orphan a window already set.

§4.2 states none of these. They are not new requirements, they are the
arithmetic of the ones it does state, and without them the cumulative averages
of R5 — "across the terms the pupil was present for" — have no reliable notion
of which term a date belongs to.

Cost to reverse: low. Each is one guard in `services/academic.py`.

### D40 — The whole admin surface is audited, not only what §4.9 lists

§4.9 requires an audit row for grading-scale and marks-obtainable changes,
account creation and password resets. Every other setup mutation writes one
too: sessions, terms, half terms, classes, houses, subjects, class subject
lists, teacher assignments, pupils, enrolments, narrative sections and
assignments, and phrase-bank entries.

§4.9's list is a minimum. "Who changed the current term" is the first question
asked when a class of results goes missing, and `audit_log` already exists —
the marginal cost is one call per write.

What those rows may **not** contain is unchanged: `services/audit.py` is still
the only writer, `FORBIDDEN_KEYS` still scrubs, and the pupil payloads carry
ids rather than names, because CLAUDE.md keeps a pupil's identity out of a log
as firmly as it keeps a score out.

### D41 — The admin screens are client-rendered, and §8.5 will need more than that

§8 says "server components by default". These screens are client components,
and not by preference.

The session lives in an httpOnly refresh cookie scoped to `api.<domain>`
(D13). The Next.js server runs on `<domain>` and cannot read that cookie, so
it cannot render a signed-in page at all. The access token is held in memory
and never in `localStorage`, where any successful XSS would read it.

For the setup screens this costs nothing: they are interactive forms used by
one administrator a few times a term.

**It does not generalise to the parent view.** §8.5 asks for a server-rendered
report card under **150 KB** of first load with no client-side fetching, and
the shared JavaScript bundle alone is already ~105 KB. Before milestone 12 one
of these has to happen:

1. The web app holds its own httpOnly session cookie on `<domain>` and proxies
   to the API server-side. The cleanest fit for §8.5, and it means a second
   place that handles sessions.
2. The report page is client-rendered and the 150 KB target is renegotiated
   with the school. Honest, but it gives up a stated requirement on the one
   page where a 3G connection was assumed.
3. The parent's PDF link carries a signed token and the HTML page is thinner
   than the PDF route — partial, and does not help the landing page.

Flagged now rather than discovered in milestone 12. Nothing in this milestone
forecloses any of the three.

### D42 — Marks obtainable: what "configured" means, and what cannot be lowered

**N2 is unanswered and nothing here invents an answer.** No column has a
default anywhere in the code.

Two judgements were needed to make the setup checklist able to say yes:

**"Configured" means the sheet's terminal column plus at least one CA test.**
Not all five CA tests: N2 is open, the school may use fewer than five in a
given half, and demanding all five would block a term on a number nobody has.
The terminal column — Mid Term Test on the first-half sheet, Exam on the
second — is required, because without it the sheet's largest component is
unvalidated.

**A maximum cannot be lowered below a score already entered against it.** §4.4
lets the school change these numbers and this does not stop that; it stops the
one change that silently makes stored data invalid. Lowering Mid Term Test to
20 when a teacher has entered 35 leaves a row that R1 would have rejected on
entry and that prints on a card as it stands. The refusal reports **how many**
entries exceed the new maximum and never the scores themselves.

Cost to reverse: low. Both are single functions in `services/marks.py`.

### D43 — Grade bands are checked over whole marks only, and the gap is real

`validate_bands` refuses overlapping bands, bands outside 0–100, and any gap
that leaves a **whole mark** unresolved.

It does **not** cover fractions, and the card's own scale is why that matters:
0–39, 40–49, 50–59 and so on leave 39.5 in no band, and `numeric(5,2)` with
R1's one decimal place permits exactly that value.

The resolution — whether a period average is rounded before banding, and to
what — is part of the unanswered **N3**. Guessing it here would put a rounding
rule in the one place nobody would look for it. So the limit is pinned by a
test, `test_fractional_coverage_is_not_claimed`, which asserts the current
behaviour and will fail deliberately when N3 is answered in milestone 9.

### D44 — A subject with scores entered cannot be removed from a class

`PUT /classes/{id}/subjects` refuses to drop an offering that has
`result_entries` behind it, and says to retire the subject instead.

R7's own direction is also guarded: an existing subject cannot be turned into
a group heading while any class offers it, because a heading carries no scores
and the existing ones would have nowhere to live.

Deleting would either orphan scores or cascade them away. Retiring keeps the
record, which is what §4.5's whole argument about reproducing a printed card
depends on.

### D45 — Test cleanup is ordered explicitly, not by autouse

`tests/integration/conftest.py`'s `session` fixture now requests
`clean_database` by name even though that fixture is autouse.

Three tests failed intermittently in fixture setup with a bare
`401 Incorrect username or password`. The cause was ordering: when the autouse
wipe lost the race against the requested fixture chain, it ran **between** a
user being committed and that user logging in. The symptom looked like an
authentication bug and was nowhere near one.

Naming the dependency makes the order a fact rather than a tendency. Cost to
reverse: none; it is one parameter.

### D46 — The test suite runs against its own database

**Raised as a known issue in milestone 5; fixed at the start of milestone 6.**
The original entry follows, then what was done.

`pytest` resolves `DATABASE_URL` from the same `.env` the application uses, and
`clean_database` empties every table before each test. Running the suite
locally therefore **destroys whatever is in the development database**.

CI is unaffected — it runs its own `postgres` service container.

Not fixed in this milestone, because the fix touches `docker-compose.yml`,
`.env.example` and the CI workflow, and that is worth doing deliberately
rather than in passing. The shape of it: a second database (`portal_test`)
created by an init script, and a `TEST_DATABASE_URL` the test configuration
prefers. Raised with the client rather than silently absorbed.

**Fixed, 2026-10-23.** Close to that shape, with two changes that make it need
no setup at all:

- `Settings.test_dsn` **derives** the test database from `DATABASE_URL` by
  appending `_test`. `TEST_DATABASE_URL` overrides it but nobody has to set
  it, so a fresh checkout is safe before anyone has read this file.
- `tests/conftest.py` — the first module pytest loads, and therefore the only
  place this can happen — rewrites `DATABASE_URL` from it **before anything
  imports `app.db`**, which builds its engine at import time. It then refuses
  to start at all if the resolved database name does not end in `_test`.
- A session fixture creates the database if it is absent and runs
  `alembic upgrade head` on it, so the schema under test is the migration
  chain's output rather than `metadata.create_all` — which would let a model
  and its migration disagree without any test noticing (rule 3).

No init script, because one only runs on a fresh `pgdata` volume and would
have missed every existing checkout. Two tests guard it: one on the
derivation, one asserting the live engine is on a `_test` database.

**One database, so one run at a time.** `clean_database` empties every table
between tests, so two `pytest` processes against the same checkout fight: the
second one's wipe blocks on the first one's locks, or fails with a foreign-key
violation naming a table it has already emptied. A killed run can leave a
connection *idle in transaction* holding the same locks, which looks identical.

To check, and to clear a stale one:

```bash
docker compose exec postgres psql -U portal -d portal_test \
  -c "select pid, state, query from pg_stat_activity where datname = 'portal_test'"
docker compose exec postgres psql -U portal -d portal_test \
  -c "select pg_terminate_backend(pid) from pg_stat_activity
      where datname = 'portal_test' and state = 'idle in transaction'"
```

Not worth solving with a database per worker: the suite is single-process by
design (one session-scoped event loop, D-note in `pyproject.toml`), and
`TEST_DATABASE_URL` is there for anyone who genuinely needs a second one.

### D47 — Never run `next build` inside the development container

The dev `web` container keeps `.next` in a named volume shared with
`next dev`. Running `next build` in it writes production artefacts into that
directory, and the dev server then serves `MODULE_NOT_FOUND` from a
half-production `.next` until the volume is emptied and the container
restarted. Worse, the build itself fails there for an unrelated reason:
`NODE_ENV=development` is set for the dev server, and `next build` under it
mixes React's development and production runtimes, which surfaces as
`Cannot read properties of null (reading 'useState')` during prerendering —
nothing to do with the page it names.

To verify a production build locally, build the image:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml build web
```

That runs `next build` in the image builder, with no `.next` volume and
`NODE_ENV` unset. It is also what CI does and what a deploy does, so it is the
check that means something.

If the dev server has already been poisoned:

```bash
docker compose exec web sh -c 'rm -rf .next/*'
docker compose restart web
```

### D48 — The single-file `openapi.json` mount does not survive a host rewrite

`docker-compose.yml` mounts `./api/openapi.json` into the web container so
`npm run generate:api` works without mounting the whole `api/` tree. Rewriting
that file from the host can leave the container's mount pointing at an
unlinked inode, and `generate:api` then fails with
`ENOENT /app/openapi.json` — the same class of problem as editing a
single-file-mounted file with `sed -i` (D10).

The fix is one command:

```bash
docker compose up -d --force-recreate web
```

CI is unaffected: its web job copies `../api/openapi.json` into place itself
rather than relying on a mount.

---

## Milestone 6 — score entry

### D49 — The grid renders the columns the server sends

§8.1 describes two layouts: "five CA tests plus Mid Term Test, or five CA
tests plus Exam". The obvious reading is two components, or one component with
a conditional. Neither is what was built.

`GET /class-subjects/{id}/entries` returns `columns` — the card's own column
list for that half — and the grid renders exactly that. The browser never
decides which half it is looking at.

**Why.** `COLUMNS_BY_HALF` in `services/marks.py` already had to exist: R1
validates against it and the Marks Obtainable screen is built from it. A
second copy in TypeScript would be a business rule in a React component
(rule 2) and the two would eventually disagree — most likely the day the
school answers N2 and a column's maximum moves.

A consequence worth knowing: a column added to a sheet later needs no
frontend change beyond a label.

### D50 — Reference data is readable by everyone in the school; only an admin may change it

§5.2's first three rows give the calendar, the subject list, the grading
scale, the narrative sections and the Marks Obtainable row to the **admin
alone**, and milestone 5 implemented that as `_school_wide_only` in
`authz/scope.py` — admin and head teacher see the rows, a teacher and a parent
see nothing.

Milestone 6 showed that to be too narrow. A teacher cannot enter a score
without knowing which half's sheet is open, what each column is marked out of,
and what grade an average earns. With those scopes closed, the grid 404s on
its own sheet.

So `authz/scope.py` now distinguishes two questions, which §5.2 conflates
because it is a table about *verbs*:

- **May this caller change it?** The admin alone. Enforced by the capability
  gates in `authz/dependencies.py`, unchanged, and asserted endpoint by
  endpoint in `test_setup_authz.py`.
- **May this caller see it?** Everyone in the school, for
  `academic_sessions`, `terms`, `assessment_periods`, `subjects`, `houses`,
  `grading_scales`, `grade_bands`, `narrative_sections` and
  `marks_obtainable` — via `_reference_data`.

None of those tables holds a pupil, a score or a comment. Every one of them is
printed on the card a parent is given. Widening sight of them reveals nothing
about any child, and the write surface did not move.

`users`, `enrollments` and `comment_bank` keep `_school_wide_only`: staff
names and contact details, which class a child is in, and the phrase bank are
not reference data.

**Cost to reverse:** low. One function, nine call sites.

### D51 — `GET /my/assignments` carries the term and its sheets, and defaults to the current term

§7 lists `GET /my/assignments?term_id=` returning a list. Two problems with
that as written, both discovered while building the grid:

1. A teacher has no endpoint that tells them which term is current — §5.2 gives
   `/terms` to the admin — so they could not supply `term_id`.
2. Nor could they discover the two `assessment_period_id`s, without which
   there is no sheet to open.

So `term_id` is optional and defaults to the current term (§2.3 puts that
setting in the platform), and the response is an object carrying the term, its
assessment periods, and the assignments. A 409 explains it when no term is
current, rather than an empty list implying there is no work.

This is the same kind of gap D37 recorded in milestone 5: not new
functionality, the missing half of a requirement stated elsewhere.

### D52 — The production overlay names its images apart

`docker-compose.prod.yml` sets `image: results-portal-api-prod` and
`results-portal-web-prod`.

Without that, both compose files build `results-portal-web`, so verifying a
production build (which D47 says to do) overwrites the development image with
one that has no source mount and no `--reload`. The next `docker compose up`
then starts it and the container restart-loops on
`Cannot find module '/app/server.js'`, with nothing to connect that to the
build run earlier. It happened twice during milestone 6 before being fixed.

### D53 — The frontend's pure logic is tested with Node's own runner

§8.1's harder requirements — inline validation, draft recovery, the autosave
indicator — are logic, and logic ships with its tests (rule 10). The project
has no JavaScript test framework, and adding one needs permission (rule 7).

Node 22 can run TypeScript directly (`--experimental-strip-types`) and has a
test runner built in, so `npm test` runs 46 tests over `lib/scores.ts`,
`lib/drafts.ts` and `autosaveLabel` with **nothing added to
`package.json`'s dependencies**.

What this buys: R1's browser mirror, the draft reconciliation (including
storage that throws, which is what a locked-down Android WebView does), and
every string in the save indicator.

What it does not: anything that needs a DOM or a React renderer. The grid
component itself, hydration, focus movement and `credentials: "include"` are
**not covered by any automated test**, and §12 puts end-to-end at milestone
13. Two consequences:

- Logic that must be tested is kept out of the component. `lib/scores.ts`
  exists for that reason as much as for rule 2.
- `tsconfig.json` gains `allowImportingTsExtensions`, and the two intra-`lib`
  imports under test are written `./scores.ts`, because Node's resolver needs
  the extension at every hop.

### D54 — R3's two averages agree today, and that agreement is the placeholder

R3 names two figures — *Mid Term Ave.* on the first-half sheet, *Total
Weighted Average* on the second — and says to "implement as two named
functions in `services/grading.py` with the current best guess clearly marked
as a placeholder". Both now exist and both compute the same thing: the pupil's
marks as a percentage of the marks obtainable for that sheet.

Different names on a printed card almost certainly mean different arithmetic,
and `total_weighted_average` is the one most likely to be wrong — "weighted"
is a word the card uses and that function does not yet honour. N3 is the
question.

The placeholder was chosen for three properties that survive whatever the
answer is:

- **Scale-free.** Whatever the maxima turn out to be (N2), the result is
  0–100, which is the range the grade bands describe.
- **Blank counts as zero, and an untouched row has no average at all** —
  exactly what R2's generated `ca_test_total` column does. A half-entered row
  reads low in both columns consistently, rather than the average disagreeing
  with the total printed beside it.
- **A column with no maximum is not on the sheet**, so it counts in neither
  the numerator nor the denominator. A school using three CA tests is marked
  out of three.

`python -m app.recompute_averages` backfills when the answer arrives, and
refuses to touch a row carrying a snapshotted `grade_letter` — a printed card
must keep saying what was printed (§4.5, rule 6). It reports how many rows it
skipped for that reason, so a formula change after an approval is visible
rather than silent.

---

## Milestone 7 — the narrative, attendance and growth

### D55 — Reading the phrase bank is a separate action from managing it

§5.2's third row reads "Grading scale, marks obtainable, narrative sections,
comment bank — **admin** ✅", with a dash in every other column. Taken
literally, a class teacher may not read the phrase bank.

That cannot be right. §4.6: "A class of 30 needs **480 written passages per
term** from one class teacher. Without a strong phrase bank this feature will
not be used as intended. Treat the comment bank as core, not optional." §8.2
puts a phrase-bank button beside every one of the sixteen sections. The row is
about *managing* the bank — adding, retiring, editing — which stays with the
admin alone.

So `policy.Action` gained `USE_COMMENT_BANK`, granted to the admin, the head
teacher (who has `head_teacher`-scoped phrases for the remark in milestone 9)
and the teacher, and denied to parents. `GET /phrases` is its own endpoint
rather than a widened gate on the admin's `GET /comment-bank`: it returns only
the **active** entries and takes no part in managing them.

This also corrects **D50**, which said `comment_bank` would keep
`_school_wide_only` on the grounds that a phrase bank is not reference data.
That was wrong in practice and the entry is left standing rather than edited,
because the reasoning is worth keeping visible: the test of "reference data"
is not whether the table sounds like configuration, it is whether a user needs
to read it to do the job the matrix gives them.

### D56 — `services/wellbeing.py` and `services/reports.py`

§4.7 says to enforce R9 "in `services/results.py` **and** with a trigger", and
§3's tree lists no module for attendance or for the report's own fields.

R9 is not in `results.py`. That module is the score sheet — R1 through R4, R7,
the bulk upsert — and attendance is a different page of the card, written by a
different person (the class teacher, not whoever teaches the subject), on a
different screen. Two modules instead:

- **`services/wellbeing.py`** — attendance and growth. §4.7's own title.
- **`services/reports.py`** — the fields that hang off `term_reports` and
  belong to no subject and no section. The class teacher's comment now; the
  head teacher's remark, `position_text` and the promotion decision when
  milestone 9 arrives, rather than each landing wherever its endpoint was
  built.

The rules still live in `services/` (rule 2) and the trigger still backs R9.
Only the file names differ from §3, which §3 now records.

**Why the service check is not redundant with the trigger.** A trigger can
only raise. It cannot say *which* of thirty pupils is wrong or which field,
and §8.3 needs exactly that to show the teacher where to look.

### D57 — Each PUT got the GET §7 omitted

§7 lists `PUT /classes/{id}/attendance`, `/growth` and `/comments`, and no GET
for any of them; nor a GET for one pupil's narrative. No screen can edit what
it cannot read, so each has its matching GET.

Same family as D37 and D51: not new functionality, the missing half of a
requirement stated elsewhere in the document. §7 now records them.

### D58 — A subject teacher may read a class's records but not write them

§5.2 reads "Attendance, growth records — **own class**", in the class-teacher
column only. Milestone 7's first draft enforced the *scope* (the class must be
one the teacher touches) but not the *relationship*, which left a subject
teacher of 4A able to write 4A's attendance.

It was found by tightening a test that had been written too loosely — it
asserted the request was refused (`status_code in (403, 404, 422)`) without
saying how. Replacing that with the exact status and message is what exposed
the hole, which is the argument for never writing the loose form: it passes
against the bug.

Both halves now hold, and they answer differently on purpose:

- **Reading** is open to any teacher the class is in scope for. A specialist
  needs to see whose records are still missing, and the page is how they see
  it.
- **Writing** requires being class teacher of that class — a **403**, not a
  404, because the class is already visible to the caller. There is nothing
  left to conceal, and naming the missing relationship ("only the class
  teacher records this") is more use than pretending the class does not exist.

The same split already applied to the narrative through
`policy.writable_narrative_sections`, which is where the pattern came from.

### D59 — `writable_narrative_sections` answers D15 sixteen times at once

`policy.can_write_narrative` answers "may this teacher write that section",
one section at a time. The narrative screen needs all sixteen answers to
render one page, and sixteen round trips to paint a page is absurd on the 3G
connection §8.5 assumes.

`policy.writable_narrative_sections` returns the whole set, using the same two
rules in the same order: a section assigned to this user, they write; every
section with no assignment at all falls to the class teacher. A section
assigned to *somebody else* is writable by neither the class teacher nor
anyone but that person — which is the entire point of the assignment, and is
asserted from both sides in `test_narrative_writing.py`.

The two functions must agree. They are deliberately written to look alike, and
the integration tests exercise the set-returning one through the endpoint that
uses it.

### D60 — Sections the teacher does not own are shown read-only, not hidden

A class teacher opening a pupil's page sees all sixteen sections, with the
specialist's rendered read-only rather than omitted.

Hiding them would be tidier and worse. The class teacher needs to see that
the section exists and is somebody's job — R8 counts it towards "complete",
so a blank they cannot see would make a pupil permanently incomplete for no
visible reason. And a specialist writing one curriculum area needs to read
what the class teacher said about the same child, to avoid contradicting it.

Reading and writing are separate questions throughout this milestone, and
this is the visible consequence.

### D61 — Argon2 costs 725 ms per login on this hardware, and the suite cannot pay it

Measured in the development container, 4 cores, with argon2-cffi's defaults
(RFC 9106 low-memory: Argon2id, time_cost 3, memory_cost 64 MiB,
parallelism 4):

```
argon2 verify: 725 ms
argon2 hash:  1503 ms
```

Two consequences, and they are different problems.

**The suite.** It performs several hundred logins — every authorization test
signs in through the real endpoint on purpose, so the 403 it asserts is the
one a browser would get. At 725 ms each that was four minutes of Argon2 and
nothing else, and it tripled the suite's runtime between milestones 6 and 7
as the authorization tables grew.

Fixed by giving `APP_ENV=test` a deliberately feeble profile
(`time_cost=1, memory_cost=8KiB, parallelism=1`) in `auth/password.py`, chosen
in one function, `hasher_for`. `tests/conftest.py` sets `APP_ENV=test`
alongside the database redirection; `test` is not `production`, so the only
other branch on that setting — `is_production`, governing the OpenAPI routes
and the Secure cookie flag — behaves exactly as in development.

Measured on `test_teacher_authz.py`, which is almost nothing but logins:
**119.3s before, 18.6s after** — 74 tests either way. Argon2 no longer appears
in the suite's slowest durations at all; the migration tests do, and those are
slow because each one creates and drops a database.

`test_password.py` asserts that **every other** value of `APP_ENV`, including
unknown ones and the empty string, gets the strong profile. Without that test
this change would be a loaded gun. An Argon2 hash embeds its own parameters,
so a hash made under either profile verifies under the other and
`needs_rehash` migrates it on the owner's next login — which is also asserted.

**The capacity question, which is for the school.** 725 ms of CPU per login,
with parallelism 4 on 4 cores, is roughly 1.4 logins per second at
saturation. §0 puts peak concurrency at "a few hundred parents on the evening
results are released". Three hundred parents signing in over two minutes is
2.5 logins per second — above that ceiling, so the queue grows and some
parents see a slow login or a timeout.

This is **not** fixed here, because lowering the cost of a password hash is a
security decision and it belongs with the school and with whoever hosts it.
What to do about it, roughly in order of preference:

1. **Measure on the real host first.** This container is not the production
   box, and the figure may be much better or much worse.
2. **Fewer logins.** The 30-day refresh token already means a parent signs in
   once a month, not once a visit (§5.1). Most of results night should be
   refreshes, which are cheap. Worth confirming against the real pattern.
3. **More cores**, which is the honest fix if the figure holds: Argon2's
   parallelism means the cost is CPU, and this is a single-host deployment by
   design (§0).
4. **Lower `memory_cost`** last, and only with the figure in front of
   somebody who can weigh it.

Raised as an open item rather than tuned silently.

---

## Milestone 8 — the submission gate

### D62 — One payload for the page and the refusal

`GET /classes/{id}/progress` returns an object with `ready`, `outstanding`,
every subject's state and every pupil's four tasks. `POST /submit` returns the
same object on success — and R10's 422 carries the same `outstanding` list,
key for key.

That identity is deliberate and it is tested
(`test_a_missing_score_blocks_and_names_the_pupil` compares the two). §8.3
disables the Send button on `ready` and lists `outstanding` beneath it, so if
the two were computed separately the screen could say "ready" while the server
refused, or list one set of gaps while refusing for another. A teacher who hit
that would have no way to proceed and no way to understand why.

The cost is a small piece of discipline in `services/submission.py`: every
outstanding item is built through `_item`, which fills **every** key including
the inapplicable ones, so the dict the 422 carries is byte-identical to the
one `OutstandingItem` validates. Without that the two differ by the keys
Pydantic adds as `null`, which is exactly the kind of difference a client
trips over once and nobody can reproduce.

### D63 — The list says whose job each item is

R10 asks for "a structured list of what is missing, by subject, by pupil and
by section". Each item carries a `kind`, and §8.3 renders it as an owner:

| kind | Who clears it |
|---|---|
| `term`, `class`, `sheet` | the administrator |
| `scores` | the subject teacher named in `teacher` |
| `pupil` | the class teacher reading the page |

This is the part that stops the support call. "Mathematics — First Half Term:
1 of 2 pupils incomplete / Okafor, Emeka / Mr Other" tells a class teacher
that the hold-up is not theirs and exactly whom to ask. A list that said only
"scores missing" would send them hunting through eight subjects.

`scores` items name up to three pupils and then "and N more", so a
thirty-pupil gap is a line rather than a wall.

### D64 — A class teacher sees every subject's progress, including other teachers'

§8.3 requires "every subject with its state and owner", which `scope.scoped_class_subjects`
cannot supply — it narrows a teacher to what they personally teach, which is
right for the score grid and wrong here.

`scope.subjects_offered_to(user, class_id)` is the wider resolver, and the
authorization moves to the **class**: the service checks the class is in
`scoped_classes` once, then lists all of its offerings filtered by
`school_id`. What crosses the boundary is counts and ownership, never a score
— `columns_filled` looks only at whether each cell is null.

The same widening applies to `_entered`, which reads score rows for the whole
class for the same reason and with the same restraint.

Reading the page needs the `SUBMIT_CLASS` capability, so it is teachers only;
the head teacher gets `/classes/{id}/review` in milestone 9, as §7 lays out.
Pressing the button needs `policy.can_submit_class` on top, and the page
reports the answer as `may_submit` rather than hiding itself — a subject
teacher looking at a stuck class should be able to see that their own sheet is
what is holding it up.

### D65 — R14 is a table, not a chain of ifs

`workflow.LEGAL_PREDECESSORS` maps each target state to the states it may be
reached from, and `workflow.transition` is one function taking the target.
Milestone 8 uses it for submit; milestone 9 uses the same function for return
and approve.

Two things fall out of it. R14's diagram is checkable against the code — a
unit test walks every arrow in the specification and every move that is not an
arrow. And a state added later cannot be transitioned to by accident, because
a target missing from the table raises at the call site rather than silently
permitting everything.

One entry is deliberately looser than the diagram: `not_started -> submitted`
is permitted, and R10 refuses it. A class nobody has touched is missing
everything, and a 422 that lists what is missing is more use than a 409 that
can only say the move was illegal.

### D66 — Two bugs found by walking the real stack

Both were invisible to the suite as written, and both came out of driving the
API the way a client does.

**"8.00" was rejected as a score.** R1 says one decimal place, and the check
read the Decimal's exponent — so `8.00`, the exact whole number eight, was
refused for carrying two decimal digits. That is precisely the form the API
returns a column maximum in, so any client that offered "full marks" as a
shortcut, or echoed a maximum back, got a 422 it could not explain. The test
is now on the **value** (`value == value.quantize(Decimal("0.1"))`), and the
browser's mirror strips trailing zeros before counting. Both have tests
naming the round trip.

**A body of newlines counted as written.** R8 and R10 asked Postgres
`btrim(coalesce(body, '')) != ''`, and `btrim` strips **spaces only** — so
`"\n\n"` survived it and a pupil with a newline in one section was reported
complete. Not reachable through the API, which `rstrip`s a passage before
storing it, so a whitespace-only body always becomes `""`; it was reachable by
any other writer, and R10 reads rows it did not write. Now one helper,
`support.has_text`, with the full whitespace set, used by R8's check, R10's
gate and the comment check — three copies of a whitespace list being three
chances to disagree about what counts as written.

---

## Milestone 9 — review, approval and the snapshot

### D67 — Approval is one transaction, and it refuses rather than half-finish

`review.approve` writes the snapshot **before** the state change and commits
once. Two failure modes it is built against:

- A class marked approved with no grades on it. The only repair would be to
  recompute them, which is precisely what §4.5 forbids — so there must be no
  state in which that is the situation.
- A class approved against **no active scale**, which would freeze every
  grade as blank, permanently. That is a `409` with a message that says so,
  not a best-effort approval (§14 A27).

A test asserts the second one leaves the class `submitted`, because "it
refuses" and "it refuses cleanly" are different claims.

### D68 — Exactly one function writes a grade, and a scan enforces it

`tests/unit/test_grade_snapshot_is_sacred.py` parses every module under
`src/app` and fails if `grade_letter` or `grading_scale_id` is assigned
anywhere but `review._snapshot_grades`. It catches `setattr(row,
"grade_letter", …)` too, which an attribute scan alone would miss.

The integration tests prove rule 6 holds *today*: they move the A+ boundary
after approval, activate the new scale, and check the card still says A+. This
scan proves the rule cannot be broken *by accident* — which is the failure
mode that matters, because nothing about it is visible until a parent
complains that their child's card and the portal disagree.

Verified not to be vacuous by planting a second writer in
`services/marks.py`, watching the scan name it, and removing it. Two further
tests keep the guard honest: one asserts the permitted function really does
write both fields (so a rename cannot silently switch the guard off), and one
asserts `recompute_averages` still skips approved rows.

Milestone 10's post-publication edit (R13) will need a second entry in
`PERMITTED`, and that should be a deliberate act with the comment above it in
front of whoever makes it.

### D69 — `overall_percentage` is frozen at approval, on a guessed formula

R6 defines *Overall Percentage* as "the pupil's aggregate as a percentage" and
then says the exact definition is **unconfirmed**. §1.4 puts it in the card's
header, so something has to fill it.

It is computed once, at approval, by `grading.overall_percentage` — the mean
of the pupil's second-half period averages across scored subjects (§14 A25).
The second half rather than both because R5 treats a term's contribution to
the annual average as its second-half *Total Weighted Average*, and that sheet
is the one carrying the exam.

**Why freeze it rather than derive it at print time.** The figure is printed
on a card a parent keeps. §4.5's argument about grades applies word for word:
a recomputed aggregate would silently disagree with the paper. So it is
snapshotted beside the grades, and `python -m app.recompute_averages` is the
documented route to moving it — on unapproved rows only.

This one is worth putting in front of the school early, because unlike the
grading scale there is no printed card to check it against: the photographed
cards have the header filled in, so the figure can be reverse-engineered from
a filled-in card if one turns up (the same photograph that would settle N2 and
N3).

### D70 — The head teacher writes while others cannot

R14 makes a submitted class read-only — for **teachers**. The head teacher's
remark, the position text and the promotion decision stay writable while a
class is `submitted` *or* `approved`, and are refused before submission
(§14 A26).

Approving and finishing the remarks are separate acts in practice: a head
teacher approves a class to unblock publication and keeps typing. Locking the
remark at approval would mean approving last, which inverts the workflow §1.6
describes.

Before submission there is nothing to remark on, and allowing it then would
have a head teacher writing about a card that is still being changed.

### D71 — A group heading reaches the card through its children

R7 keeps a heading out of `class_subjects` entirely — it carries no scores, so
`services/subjects.py` refuses to offer one to a class. But §9 prints "English
as a spanning group heading over its five sub-rows", so the card needs the
heading's **name**.

The review payload therefore carries `parent_subject_name` on each child row
rather than inventing a heading row server-side. The renderer groups by it,
which is also what milestone 11's PDF template will do. The alternative — a
synthetic row with no `class_subject_id` — would put a thing that is not a
class-subject into a list of class-subjects, and every consumer would have to
know to skip it.

### D72 — §5.2's dash in the admin's column is deliberate

Review, approve, return and the remark are the head teacher's and **not the
admin's**, which is the cell most likely to look like an oversight. §1.6 keeps
approve and publish as two steps held by two people, and
`test_review_authz.py` asserts the admin gets a 403 on all five endpoints.

The admin's route to a changed grade is `PATCH /entries/{id}` after
publication (R13) — audited, with a reason required, and resolving against the
snapshotted scale rather than today's. That is milestone 10.

---

## Milestone 10 — publication, withholding and the audit log

### D73 — Three parent endpoints land in milestone 10, not 12

§12 puts the parent portal at milestone 12, but milestone 10's criterion is
"withheld pupil's parent sees the R12 message" — and a message about a report
cannot be demonstrated without the endpoint a parent reads it from.

So `GET /my/children`, `/my/children/{id}/reports` and
`/my/children/{id}/reports/{term_id}` exist now, answering exactly one
question: may this be opened? §8.5's screens, the card payload, the PDF link
and the acknowledgement stay in milestone 12.

The unavailable answer is a **200 with the message**, not a 404 and not a 403.
"Not yet available" is a normal answer to a reasonable question — the single
most common thing a parent will do in this system is open a result the evening
before it is released — and a 403 would confirm the report exists, which R12
is careful not to do.

### D74 — R12's sentence is defined once and tested character for character

§6 quotes the message, so `publication.UNAVAILABLE_MESSAGE` holds it verbatim
and `services/parents.py` imports it rather than repeating it.

Three things are asserted about it, and the third is the one that matters:

- it is exactly "Result not yet available. Please contact the school.";
- it is the same string on the list and on the direct URL;
- the response **says nothing else**. A test greps the whole payload for the
  withholding reason and for the words "withheld" and "withhold" and requires
  all three absent.

That last test is there because the obvious implementation leaks. A payload
with `state: "withheld"` and `reason: null` tells a parent their child was
singled out, and a parent reading that on a phone in a shop has learned
something the school meant to tell them in person.

### D75 — `PATCH /entries/{id}` was unreachable, so the lookup it needs exists

Found by driving the live stack: §7 lists R13's PATCH under the admin's
publication block, and nothing an admin may call returns an entry id. The
score grid is teacher-only (§5.2) and the review payload is the head
teacher's; the admin got a 403 from both.

`GET /pupils/{id}/entries?term_id=` closes it — one pupil at a time, because
that is the shape of a correction ("Ada's Mathematics exam mark is wrong"). It
returns each row's id, its columns, its stored scores, its average, its
snapshotted grade and whether that grade is frozen.

The same missing half D37, D51 and D57 record, and the fourth time it has been
the admin-versus-teacher boundary that hid it. A test asserts the lookup's
output is the PATCH's input, so the pair cannot drift.

### D76 — R13 regrades against the row's own scale, and the scan enforces it

`publication._regrade_against_snapshot` is the **second and last** function
permitted to write `grade_letter`, and its entry in
`test_grade_snapshot_is_sacred.py`'s allowlist is conditional on how it does
it: it reads the scale from `entry.grading_scale_id`, never from
`active_scale`. A test greps the function body for both.

Why it has to be that way: the rest of that card was graded against the
snapshot. If the school has since changed a band, a corrected row graded
against today's scale would leave one line of a printed card impossible to
explain — the same failure §4.5 exists to prevent, arriving through the one
door §4.5 leaves open.

The response reports `grade_changed`, because that is the question the admin
is actually asking: it decides whether the card has to be reprinted.

### D77 — Publishing twice is harmless

The admin will publish a class, notice something, correct it and publish
again. A second run therefore publishes whatever is still in draft, leaves
already-published rows and their timestamps untouched, and reports all three
groups separately (§14 A28).

The withhold list is read as the current intention rather than as a delta, so
a second publish with an empty list releases nobody — releasing is
`POST /reports/{id}/release`, deliberately per pupil, because R12 says
withheld pupils are released *individually*.

### D78 — The audit log is the one place scores travel in a payload

§4.9 asks for before/after values on a post-publication edit, and the question
that answers — "what did this card say before?" — cannot be answered without
them. So `audit_log.before`/`after` carry actual scores for R13's edits, which
is the single exception to CLAUDE.md's standing rule, and it is why
`scope.scoped_audit_log` admits only the admin and the head teacher: the same
two roles who already see every card.

Everything else audited in this system records counts, field names and ids.
The grep tests in the score, narrative, attendance and remark suites all
assert that, and this is the one place they do not.

§5.2 marks the head teacher's access "read-only". In a GET-only resource that
is the same rows; what makes it read-only is that no endpoint writes or
deletes one, and `services/audit.py` is the only writer in the codebase.

---

## Milestone 11 — the report card PDF

### D79 — Two approved dependencies, and one test-only one

WeasyPrint and Jinja2 are named in §2's stack table and in CLAUDE.md, so they
are the approved choice rather than an addition; the Dockerfile has carried a
comment since milestone 1 saying their native libraries would arrive here.

`pypdf` is new and is **dev-only**. §9's own criterion is a golden-file test
comparing the PDF's *extracted text*, and WeasyPrint writes PDFs without
being able to read one back. Nothing the application ships imports it.

### D80 — The fonts are pinned in the image

`fonts-dejavu-core`, and the stylesheet names only DejaVu families.

§9 requires byte-identical output from identical data, and a PDF's text
layout is a function of the exact font metrics the renderer finds. A machine
with a different font set renders a different file from the same data, and
the golden file then fails for a reason nobody can see in the diff.

### D81 — The signed download sits outside `/api/v1`

`GET /reports/download/{token}` carries no session and declares no
capability, because the token **is** the authority. That is what makes the
link usable by a browser's download manager, a print dialog and a PDF viewer,
none of which send an Authorization header.

Mounting it outside the versioned prefix keeps it out of
`test_route_coverage.py`'s capability scan **by construction** rather than by
an exemption somebody could widen. Everything inside `/api/v1` still needs a
gate, and the scan still says so.

### D82 — Cards are cached on the host, not in a bucket

§9 fixes the object key and §11's diagram puts it in R2.
`app/pdf/storage.py` writes to a directory instead, and is the whole seam an
R2 implementation would have to satisfy: `put`, `get`, `exists`.

§0 is a single host; §2.1 says to generate on demand and cache the artifact.
A bucket adds an account, a credential and a network dependency on the
results-night path, and in development a MinIO container nobody asked for
(rule 8). The key is still versioned, because R13 requires it: a correction
writes `-2.pdf` beside `-1.pdf` and the card the parent already has is
retained.

**Cost to move:** one class and one setting (§14 A31). The backup story
changes with it — §11 already sends nightly dumps to R2, and a host directory
needs to be in that.

### D83 — The school needs its own copy, so there is a staff route

§7 gives the PDF only to a parent. §9 says the school "will compare your
output to the paper line by line", and publication is the admin's — so
without `GET /pupils/{id}/card` an administrator would have to sign in as a
parent to see what a parent gets.

It does **not** require publication, deliberately: the point of checking a
card is to check it before it goes out.

The same missing half as D37, D51, D57 and D75, and the fifth time it has
been the admin-versus-parent-or-teacher boundary that hid it.

### D84 — The stylesheet was being HTML-escaped, and the card rendered unstyled

Found by a CSS parse warning, not by a failing test. The template inlines the
stylesheet, Jinja2's autoescaping is on — correctly, because a narrative
passage is free text a teacher typed — and `font-family: "DejaVu Sans"`
arrived as `font-family: &#34;DejaVu Sans&#34;`.

WeasyPrint reported it, dropped the rule and carried on. The card still
rendered: right content, default font, default sizes, no table borders. It
would have passed every test that checked *what* the card said, and the
school would have found it.

Fixed by wrapping the stylesheet in `markupsafe.Markup` — it is a file in
this repository, not user input — and the golden files were regenerated
afterwards. Worth remembering as a shape: autoescaping protects the data and
silently breaks anything that is deliberately markup.

### D85 — `SOURCE_DATE_EPOCH`, because fonts carry a clock

§9: "same data renders byte-identically, so regeneration is verifiable". It
did not, and finding out why took three wrong guesses:

- the difference sat inside a **compressed stream**, which looked like a
  compression artefact — `uncompressed_pdf=True` made no difference;
- `PYTHONHASHSEED=0` made no difference, so it was not set-iteration order;
- `full_fonts=True` **did** fix it, by embedding whole faces — and took a
  20 KB card to 420 KB, past §9's own 300 KB budget.

The cause is the embedded font **subset**: fontTools writes its
`head.modified` timestamp from the clock, so two renders a second apart
differ. fontTools honours `SOURCE_DATE_EPOCH`, the reproducible-builds
convention, and with it set the same card renders to the same bytes across
processes.

Set in `app/pdf/render.py` rather than the Dockerfile, so it holds wherever
the code runs, and with `setdefault`, so an operator who has set their own
value keeps it. `test_the_card_is_deterministic` is what would notice if a
future WeasyPrint reintroduced a clock.

### D86 — The golden file is extracted text, and never updates itself

`--golden-update` is a flag somebody types. A golden file that rewrote itself
on mismatch would assert nothing, and the reason to commit the card's text is
that a change to it appears in a diff a person reads.

Text rather than bytes for the same reason: a reviewer can see that the
Marks Obtainable row moved or a column vanished. The byte-level guarantee is
a separate test.

Two artefacts of PDF text extraction survive into the committed files, and
are left there: `Beginning of T erm` (kerning between T and e) and
`CA TESTTOTAL` (a heading wrapped across two lines in a narrow cell). Both
are stable, both are what the PDF actually contains, and "tidying" them would
mean the golden file no longer matched the document.

### D87 — The suite gets its own report store

The same shape as D46's database, and for a sharper reason. §9's object key
is deliberately stable — `reports/{session}/{term}/{admission}-{version}.pdf`
— so two tests using the same fixture names produce the same key, and the
second reads the first's PDF out of the cache. "Was this generated or
served" then stops being answerable, which is exactly what the caching test
asks.

An autouse fixture points `report_store` at a `tmp_path` per test, which also
means a test run cannot leave cards behind in the development volume.

---

## Milestone 12 — the parent portal

### D88 — The report is the gate; the card's rows are not scoped again

`reportcard.build` reads a pupil's score rows filtered by school, pupil and
period — **not** through `scope.scoped_result_entries`, which returns nothing
to a parent by design (milestone 6: "a parent reaches scores through their
child's published report, never through this table").

Found by the card coming back with no subject rows for a parent who was
looking at their own published result.

The authorization is one step earlier and is stronger for it: `build` resolves
the pupil through `scoped_pupils` and the report through
`scoped_term_reports`, which for a parent means **their own child** and
**`state = 'published'`** (R12). Reaching the score query at all means the
card may be read; filtering again would only mean a parent's own card came
back empty.

`test_the_card_gate_is_the_report_and_it_holds` pins what still stops another
family: three gates, each sufficient on its own.

### D89 — The parent view is server-rendered, with its own session

D41 left three routes open and said one had to be chosen before this
milestone. §8.5 chooses for us: "Server-rendered, target under 150 KB first
load, **no client-side fetching for the report itself**… Assume a 3G
connection on a low-end Android device."

Option 1, then. The web server holds its own httpOnly cookie on `<domain>`,
reads it in a server component, exchanges it for an access token over the
Docker network, and sends HTML.

**The API did not change.** Its refresh token is absent from every response
body on purpose — "returning it in the body would hand it to any successful
XSS" — and lives only in an httpOnly cookie on `api.<domain>`. So the web
server behaves like a browser: it reads the `Set-Cookie` the API sends and
replays it as a `Cookie` header on the next call. The access token never
reaches the parent's browser at all, which is stronger than the staff
screens, where it lives in memory.

Three consequences worth knowing:

- **Every page load rotates the refresh token** (§5.1), so the rotated value
  is written back. A rotation that was not stored would sign the parent out
  on their next click, and reuse detection would revoke the family.
- **`AuthProvider` moved out of the root layout** into `(auth)` and
  `(staff)`. It was making every page — including the parent's — carry the
  client session machinery.
- **`cache: "no-store"` on every call.** Next's default fetch caching would
  happily serve one child's card to the next person on a shared device.

#### Rendering reads; one route handler writes

Next.js forbids a server component from setting a cookie, and that is not a
detail to work around — it is the right rule here. A page that renewed the
session during render would consume a rotating refresh token it could not
store, signing the parent out on their next click and tripping reuse
detection as it went. The first version of this did exactly that and returned
a 500.

So the access token is cached in a **second** httpOnly cookie, `sshms_access`,
for a minute less than its own thirty, and pages only ever **read**:

| State | What a page sees | What it does |
|---|---|---|
| `live` | an unexpired access cookie | renders |
| `stale` | refresh cookie, no access cookie | one 303 through `/api/session?next=…` |
| `signed-out` | neither | 303 to `/` |

`/api/session` is a route handler, which may write: it refreshes, stores both
tokens, and sends the parent back where they were. One extra hop every half
hour, and no magic. `currentSession` is wrapped in React's `cache`, so the
shell and the page inside it share a single `/auth/me` call.

The redirect is **relative** — `Location: /children`, not an absolute URL.
Behind the reverse proxy the only absolute URL a handler can build is the
container's own `http://0.0.0.0:3000/…`, a dead host from the parent's phone.

### D90 — The parent's two actions need no JavaScript

The download is a plain `<a href>` to a Next route handler, and the
acknowledgement is a `<form>` posting to a server action. Both work with
JavaScript switched off, which is the honest reading of "assume a 3G
connection on a low-end Android device" — the first thing that fails on a bad
connection is the bundle.

The download handler also keeps the signed URL server-side: it follows the
API's 302 itself and streams the PDF back, so the five-minute link never
reaches an address bar where it could be copied into a group chat.

### D91 — `next=` is an allowlist by shape

`/api/session?next=…` arrives in a URL, so it arrives from anywhere. A
redirect an attacker controls, reached by signing in, is what makes a
phishing link look legitimate.

`web/lib/server/next-path.ts` keeps a same-origin path and replaces anything
else with `/children`. Refused: anything not starting with `/`; `//host` and
`/\host`, which are protocol-relative and leave the site while looking like
a path; and any control character, which could split the `Location` header.

It is a pure module with no Next.js import so it can be tested directly, and
`next-path.test.ts` asserts the refusals one by one — including that the
fallback is itself a local path, since otherwise every refusal would *be* the
open redirect.

### D92 — Both halves of a term, not just the one in their hand

§8.5 says "published terms → the report card", and §9 prints a card **per
half term**. The second half is the default, because it is the sheet the
parent holds: it carries the cumulative columns and the term's comments. But
the first half is a link away rather than hidden — the school assessed it,
the API already serves it under `?half=`, and nothing in §8.5 says a parent
may see half a term.

This is **N5** reached from the other side. N5 asks whether parents receive
the first-half sheet at mid term; publication is per **term** (R12), so a
parent sees a term or nothing, and which sheet they then read is a view
rather than a release. Showing both answers the question in the only way
that cannot be wrong, and the school's real answer removes a link or changes
a default.

Two links and a query parameter, on both the screen and the PDF. **Cost to
reverse: low** — delete the `nav` and the `searchParams` read; the default
is unchanged.

### D93 — "Never log a pupil's identity" is a test, not a habit

CLAUDE.md forbids a score, a comment, a token, a hash or a pupil's identity
in a log line. That held for eleven milestones by attention alone, and then
`parents.acknowledge` logged `pupil_id` — not a name, but one join from a
child, with the database open beside the engineer reading the log.

So it is now `tests/unit/test_logs_name_no_pupil.py`: an AST scan over
`src/app`, one parametrised case per `logger.*` call, failing on any `extra=`
key that names a person rather than a row. The safe ids are the row's own —
`report_id`, `class_id`, `entry_id`, `key` — and those are what every call
site already used.

A static scan rather than a `caplog` assertion, because the breach that
matters is the log line nobody thought to test: an `extra=` dictionary grown
one field at a time. Verified by planting `pupil_id` back and watching the
named case fail.

### D94 — The sign-in page reports a code, never a message

The parent's sign-in is a server action on a page with no JavaScript, so a
failure is reported by redirecting back with a query parameter. The first
version put the API's own sentence there, and that is a mistake: a query
parameter is attacker-supplied, so the sentence on the school's sign-in
page, under the school's name, becomes whoever sends the link's to write.
"Your account is suspended. Call 0800 555 0199 to restore it." React escapes
it, so it is text and not script — but a convincing sentence is the whole of
a phishing page.

So `signIn` returns a **reason** — `credentials`, `locked`, `unavailable`,
derived from the API's status (423 is the §5.1 lockout, 401 is a wrong
identifier *or* password and the API never says which) — and
`lib/sign-in-message.ts` maps the small closed set to the page's own wording.
An unrecognised code reads as the generic failure, which is the point:
nothing from the URL reaches the page as words. The lookup is a `Map` rather
than an object, so `?error=__proto__` finds nothing.

#### And staff do not keep a session at this door

`/` is the parent's door. A staff member who signs in here was being sent on
to `/login` with the web-side refresh cookie still set — a second live token
family, in a cookie the staff screens know nothing about and would never
revoke. Now the action signs that session out, at the API too, before
redirecting.

### D95 — What §8.5's 150 KB actually measures, and what it came to

`next build` reports "First Load JS", which is a count of JavaScript and
excludes the stylesheet, the HTML and the polyfill chunk. §8.5 says "under
150 KB first load", which a parent's phone reads as *everything it
downloads*. So the figure was measured against the production image rather
than taken from the build table: the image on the compose network, a real
signed-in session, `curl --compressed` for each asset the page references.

| | `/children` | the card |
|---|---|---|
| HTML (gzip) | 4.3 kB | 8.5 kB |
| CSS | 4.8 kB | 4.8 kB |
| JS, five module chunks | 109.5 kB | 109.5 kB |
| **Total** | **≈ 118 kB** | **≈ 123 kB** |

Under the target, and all but 9 kB of it is the React and Next runtime that
every page in the app shares — the parent's own pages contribute 177 B each,
because they are server components.

The one asset that looked like a problem is `polyfills-*.js`, 39.6 kB gzipped,
which would put both pages over. It is emitted with `noModule`, so a browser
that understands ES modules never requests it, and every Android Chrome
since 2017 does. It is counted out for that reason and not because it is
inconvenient.

What is **not** yet tested is §8.5's other half: "assume a 3G connection on a
low-end Android device, and test against that." Byte counts are a proxy for
it. The real thing needs a throttled browser, which is milestone 13's E2E
work.

## Milestone 13 — hardening

### D96 — The per-IP login limit is a table, not a counter in memory

§5.1 asks for two defences on login and milestone 2 built one: "lock for 15
minutes after 5 failed attempts; **rate-limit login by IP too**". The second
was outstanding, and reading the login path showed why it is not optional.

The lockout counts failures **against a user row**. The attack it cannot see
is one address working through a list of identifiers: no single account ever
reaches five failures. Worse, `services/auth.py` says this of an unknown
identifier —

> No audit row: there is no `school_id` to attach it to, and `audit_log`
> requires one.

— so the cheapest attack is also the one that leaves the least trace. Neither
the lockout nor the audit log sees it.

**Where the counter lives.** A Postgres table, `login_attempts` (migration
0004), holding an address and a moment and nothing else. Not an in-process
window, because production runs two uvicorn workers: an attacker would get
twice the allowance and a deploy would forget everything. One insert per
login attempt, at a school of ~450 accounts, is not a cost worth optimising
away. It is the only table in the schema with **no `school_id`** — an attempt
is recorded before any user is found, so there is no school to attribute it
to.

**Attempts, not failures.** A successful login spends allowance too. What is
being limited is volume from one address, and an attacker holding one valid
account should not be able to hide behind it. The cost is real and worth
stating: a parent behind a hotspot someone else exhausted waits with them.

**Before the password, not after.** `enforce` runs before `verify_password`,
so a refused request does no Argon2id work. Argon2 is deliberately expensive;
an unthrottled login endpoint is a CPU amplifier pointed at the one host this
runs on.

**20 per 15 minutes** (A34), with a 429 and `Retry-After`, the message
carefully naming no account — §5.1's 401 is careful not to be an enumeration
oracle, and the 429 must not undo that. Both numbers are environment keys, so
a school that shares one connection can be given more room without a deploy.

The two defences are tested apart on purpose: `spend_the_allowance` uses a
fresh identifier each time, so no account locks, because otherwise a 429 test
could pass on the strength of a 423 it never saw.

### D97 — `pg_dump` lives in the API image, from PGDG

§11 wants a dump "immediately before every publish", and that dump is taken by
the API process. It cannot be delegated to the postgres container — nothing
in the API can exec into another container — so the client has to be in the
API image.

From PGDG rather than Debian, because the major version must match the
server. Bookworm ships client 15 against a server 16, and pg_dump refuses
outright to dump a server newer than itself. A client/server mismatch is
exactly the kind of fault nobody finds until the restore, which is the one
moment it must not be found. The first attempt simply asked apt for
`postgresql-client-16` and failed with exit 100, which is how this was
discovered rather than assumed.

Custom format (`-Fc`): compressed, and `pg_restore` can read a single table
out of it — which matters when the thing to undo is one class's publication
rather than a whole term.

Two details that are security, not style. The password reaches pg_dump
through `PGPASSWORD` and never through argv, because `ps` shows argv to
anyone on the host. And a failure reports **the exit code only**, never
pg_dump's stderr: a libpq connection error quotes the DSN, and the DSN
contains the password.

### D98 — The E2E journey clicks every screen and types representative work

§10 names one E2E journey: "Full term: set up → enter both periods →
narrative → submit → approve → publish → parent downloads and acknowledges."

Driven entirely through the browser, "enter both periods" alone is 10 pupils
× 12 subjects × 7 columns × 2 halves — about 1,700 cells — and the narrative
is 16 passages per pupil, 160 more. That test runs for an hour and fails for
reasons nobody can read.

So the split is: **every screen and every state transition happens in the
browser**, with representative work typed into each — a score into the grid
(and checked after a reload, because §8.1's autosave is the bespoke part), a
passage into the narrative screen, the second half's maxima into the admin
form, submit, approve, publish, and the parent's card, download and
acknowledgement. The remaining bulk is filled **through the real API as the
real role**, with the same validation and the same authorization the screens
go through. Nothing is faked and no rule is bypassed; it is simply not typed.

Two consequences worth knowing:

- It runs at a **phone viewport** (`devices["Pixel 7"]`), because §8.1 and
  §8.5 both specify one. A control that exists only in the desktop layout
  fails here.
- It needs a **freshly seeded** database, because a class can only be
  published once. Re-running it against a stack it has already run against
  fails at submit, which is right.

`retries: 0` and `workers: 1`: the journey is one story told in order, so
parallelism would not be faster, only wrong, and a retry would hide the
ordering bug this is most likely to catch.

Microsoft's own Playwright image, behind a compose profile so
`docker compose up -d` never starts it, because Playwright does not support
musl and the web service is `node:22-alpine`. The image tag and the
`@playwright/test` version must match — the client and its browsers ship
together.

### D99 — The restore drill, performed

§11 does not ask for a backup; it asks for a *tested* one. "Document and test
the restore procedure; an untested backup is not a backup." So this was run
rather than written, on **2026-11-05**, against the development database —
which held a small but real school: 4 pupils, 48 score rows, 32 narrative
passages, and 2 **published** term reports with grades already frozen.

```
before                                    after restoring into a fresh db
 pupils | passages | entries | reports     pupils | passages | entries | reports
      4 |       32 |      48 |       2          4 |       32 |      48 |       2

published|2                               published|2
alembic                                   0004

SSHMS/2026/001|Compr. & Poetry|A+|100.00  SSHMS/2026/001|Compr. & Poetry|A+|100.00
SSHMS/2026/001|Computer|A+|100.00         SSHMS/2026/001|Computer|A+|100.00
```

Then the swap, the API back up, `alembic current` → `0004 (head)`, `/readyz`
→ 200, and a parent's published card opened through Caddy still reading
`CONTINUOUS ASSESSMENT FOR FIRST TERM`, `Overall Percentage 100`,
`MATHEMATICS … A+`.

That last check is the one that matters and the one a row count cannot make.
§4.5 forbids recomputing a grade on a published result; a restore that
silently regraded would be the worst outcome this system has, so the drill
ends by **looking at a card**, not by counting rows.

Four things the drill taught, now in `docs/RUNBOOK.md` §3:

1. **Restore into a fresh database and rename.** `pg_restore --clean` over a
   database being read leaves a half-restored schema and no way to tell how
   far it got. `createdb portal_restored`, restore, verify, then two `ALTER
   DATABASE … RENAME`s. The old one is kept as `portal_broken_<date>`.
2. **The dumps must be visible to both containers.** `pg_dump` runs in `api`
   and `pg_restore` in `postgres`. The compose file now mounts the volume in
   both — `/var/lib/portal/backups` and a read-only `/backups` — because the
   alternative is starting every restore with a file copy, under pressure.
3. **The object key must not repeat the store's name.** The first dump landed
   at `backups/backups/2026/…`: the key carried a `backups/` prefix copied
   from `pdf/storage.py`, where it is right because that store is generic.
   This one is a directory of nothing but backups, so the key is now
   `<year>/portal-<timestamp>Z-<reason>.dump`.
4. **A restore invalidates sessions and leaves newer PDFs behind.** Neither
   is a fault, and both are things to tell the school *before* rather than
   after. Written down in the runbook.

**What is still missing, and it is not small.** The dumps sit on the same disk
as the database. That survives a bad migration, a wrong `UPDATE` and a
mistaken publish — which is most of what actually happens — and it survives
nothing at all if the host is lost. §11's diagram puts them in R2. Until that
account exists the runbook carries an `rclone` line and a note saying plainly
that this is the one open item.

### D100 — The E2E found a real bug on its first honest run

Milestone 12 moved `AuthProvider` out of the root layout so the parent's
server-rendered pages would not carry the client session machinery (D89). It
went into **two** route groups: `(auth)` for the sign-in screens and
`(staff)` for everything behind them.

That was wrong, and nothing until now could see it. Signing in at `/login`
and arriving at `/admin` crosses a route-group boundary, so React unmounts
one provider and mounts another — and §5.1 keeps the access token **in
memory** (D41). It was dropped on the very first hop after sign-in.

In production the refresh cookie covers it: the new provider's mount calls
`POST /auth/refresh` and gets a token back. In development nothing covers
it, for a reason worth writing down, because it will catch someone else:

> Chrome treats `localhost` as a **public suffix**. So `localhost` and
> `api.localhost` are cross-**site** in development, while `portal.x.ng` and
> `api.x.ng` are same-site in production. `SameSite=Lax` therefore withholds
> the refresh cookie in development and sends it in production.

A11 predicted exactly this when the API was given its own hostname — "can
produce dev-only cookie puzzles" — and here it is. It errs safe: development
is stricter than production, so anything working locally works deployed.

**The fix** is one provider spanning the sign-in and what it leads to:
`/login` and `/change-password` moved into `(staff)/(signin)/`, and the
`(auth)` group is gone. The parent's pages still carry nothing.

Three smaller things the same run turned up, each now a comment where it
belongs:

- **`page.reload()` cannot be used on a staff screen in development**, for
  the reason above. The journey asserts persistence by navigating away and
  back *inside* the app instead, which re-fetches from the API and proves
  the same thing — the value was saved, not merely held in state.
- **"Saved" is not an assertion.** The autosave indicator is a live status;
  once a save lands and the sheet refetches, it returns to "No changes". The
  journey waits for nothing to be outstanding and then checks the value is
  there, which is what a teacher actually cares about.
- **`getByLabel` does not find these `<select>`s.** Each sits *inside* its
  own `<label>`, so the label's text content is "Class" followed by every
  option; the accessible name is still "Class", so the journey locates them
  by role. Harmless in the app, and worth knowing before the next test.

And one where waiting on the obvious word was the bug: the publish screen's
own prose reads "A class is published once the head teacher has approved
it", so waiting for `/published/i` matched instantly and the assertion raced
an in-flight publish. It now waits for ten "Hold back" buttons — something
only a publication produces.

### D101 — What the journey needed to become trustworthy

It passed, then failed, then passed. None of the intervening failures were
in the application, and each one is now a comment where the next person will
find it.

**A silent submit.** On a loaded machine the sign-in click occasionally
landed with nothing sent — `audit_log` showed no attempt at all, successful
or failed, so the request was never made. That is the development Next
server compiling a route on first request, and a button that is visible and
enabled before React has finished wiring it. `signInAsStaff` submits up to
three times, and **only** when the screen stayed silent: if the API refused
us, the helper raises with the refusal instead of hammering it. Not
Playwright's `retries`, which would re-run a whole step of a serial journey
to fix one click.

The parent's sign-in needs none of this, and the reason is the design: it is
a `<form>` posting to a server action, so it works before any JavaScript has
loaded (D90). It is the steadiest screen in the journey, which is a pleasant
way to be shown that §8.5's "3G on a low-end Android device" was worth
taking literally.

**Timeouts of 150 s, not 60.** Twice what a passing step needs, for a reason
that is about first visits rather than about the app: the development server
compiles each route the first time it is asked for, and the PDF step renders
through WeasyPrint on first request. A step that opens two new screens pays
both.

**`npm ci` was costing minutes per run.** It deletes `node_modules` and
reinstalls from scratch, and the container keeps them in a volume between
runs — so it was minutes spent undoing itself, and one run died on an
`ETIMEDOUT` fetching packages it already had. The install is now conditional
on the install being missing.

**It needs a freshly seeded database and says so.** A class can only be
published once, so a second run against the same stack fails at submit.
`docs/RUNBOOK.md` §4 has the four commands, and CI does them in order.

What the journey proves that nothing else did: §11's pre-publication dump
really is taken — three runs, three `*-pre-publish.dump` files beside the
drill's — the ten reports really do reach `published`, and a parent really
can open the card, download the PDF and acknowledge it from a phone-sized
browser.

---

## The interface — sidebar, loading states, a route per view (2026-11-07)

Not a milestone: §12's build order finished at 13. This is a round of work on
the interface, asked for in three parts — a navigation shell with a real
visual identity, loading states everywhere, and a route per view instead of
components stacked on one page. The rules did not change; §13's open
questions did not move.

### D102 — Navy and gold, and `--accent` kept its name

The school's own report card is printed black on white
(`api/src/app/pdf/templates`), so there was no brand palette to inherit and
no logo file to use. The scheme is **navy with gold**: the register a school
is already read in, and distinct from the generic blue that was there before.
Green now has exactly one job — something succeeded — so a green badge never
has to be told apart from a house colour.

Every token gained a *soft* counterpart (`--brand-soft`, `--danger-soft`, and
so on) so a badge or a notice can have a background rather than only a
border, in both themes.

`--accent` survives as an alias of `--brand` rather than being renamed. Every
screen built before this round reaches for it, and a rename would have been
a hundred-line diff whose only effect was to make the diff bigger.

### D103 — The staff screens got a sidebar; the parent's pages did not

`components/shell/app-shell.tsx` is one shell for all three staff roles:
collapsible icon rail from `lg` up, drawer below it, header with the signed-in
name and an avatar. The collapsed/expanded choice is remembered in
`localStorage`, which is the right home for it — a per-browser convenience,
not state the server has any business knowing, and a read that throws in a
private window simply leaves it expanded. Admin, teacher and head teacher had
three near-identical layouts; they are now one `StaffShell` and a list of
links.

The teacher's and the head teacher's sidebars are populated from
`/my/assignments` and `/review/queue` respectively — one extra request per
shell, spent so that the sidebar is navigation rather than decoration. §8.3's
class page is where attendance, growth and the comment live, and reaching it
used to mean going back to the landing page first.

**The parent's pages deliberately have no sidebar.** §8.5 is the one hard
number in §8 — under 150 KB of first load, 3G, a low-end Android device — and
a collapsible sidebar is client state. It would buy a drawer for a journey
three screens long that breadcrumbs and a back button cover without a byte of
JavaScript. Those pages get the same palette, the same cards and badges and
the same header, so it is visibly the same portal; only the navigation is
sized to the journey. What the budget looks like after the change is in D106.

### D104 — A route per view

Every list that opened a detail beneath itself now navigates to it. Each of
these was a page you could not link to, could not reload, and could not leave
with the back button:

| Was | Is |
|---|---|
| `/children` listing each child *and* their terms | `/children` → `/children/[pupilId]` → `/children/[pupilId]/[termId]` |
| `/admin/classes` with a `ClassDetail` panel under the table | `/admin/classes/[classId]` |
| `/admin/calendar` with a term panel inside a table inside a panel | `/admin/calendar/[termId]` |
| `/admin/accounts` with a children panel under forty rows | `/admin/accounts/[userId]` |
| `/admin/publish`, two selects and the class below them | `/admin/publish/[classId]`, and R13's correction at `/admin/publish/[classId]/[pupilId]` |
| `/teacher/class/[classId]?tab=…`, five tabs switched by `router.replace` | five routes under `/teacher/class/[classId]/` |

Three of those are worth their own sentence.

**Publishing** is the one irreversible action on the admin's screens, and it
used to happen at a URL that said nothing about what was about to be
published. It now happens at `/admin/publish/{classId}`.

**R13's correction** — changing a score after approval, reason required and
audited — used to expand inside a row of forty. It has a page.

**The parent's list page got faster by losing work.** It used to fetch every
child *and* a reports call per child, and wait for all of it before painting.
The terms moved down a level, so the page §8.5 is strictest about makes one
request instead of `1 + n`.

The five class views stayed visually tabs. What changed is that each is a
real route, so each code-splits, streams its own skeleton, and can be linked
to; the term and the class summary are fetched once in the layout and handed
down through context, which is what keeps five routes from being five
duplicate fetches.

### D105 — Loading states: skeletons where the shape is known

A spinner says "wait". A skeleton says "wait, and here is what is coming",
which on §8.1's patchy data is the more useful sentence — so `SkeletonTable`,
`SkeletonCards`, `SkeletonPanel` and `SkeletonPage` replaced `<Spinner/>`
nearly everywhere. `Spinner` survives for the few places that genuinely do
not know the shape: a blob being fetched, a session being checked.

Three mechanisms, each doing a different job:

- **`loading.tsx` per route segment.** This is the App Router's own
  code-splitting boundary: the route below it is fetched lazily and the
  skeleton shows while its chunk *and* its data are on the way. Twelve of
  them now.
- **`resource.loading` inside client pages**, for data arriving after the
  chunk.
- **`loading` on `Button`**, which disables it, marks it `aria-busy` and
  swaps the leading icon for a spinner — **without changing the label**. A
  label that becomes "Saving…" moves the button under the finger still on
  it, and makes every test that finds the button by name race the request.
  Both of those were real: the old buttons did change their labels, and the
  E2E had to work around it.

The shell has a skeleton of its own shape, drawn while the session is being
restored. A spinner in the middle of an empty page used to be the first thing
a teacher saw on every cold load.

### D106 — One client component on the parent's pages, and what it cost

`components/submit-button.tsx` uses React's `useFormStatus` so that tapping
"I have seen this result" or "Sign in" shows a spinner. It is the only client
component on §8.5's pages and it is there for a reason specific to the
connection §8.5 names: on 3G, a tap with no acknowledgement for four seconds
reads as a tap that missed, so the parent taps again.

It degrades exactly as the rest of those pages do. With JavaScript switched
off it is an ordinary `<button type="submit">` in an ordinary `<form>` posting
to a server action — what was there before — and the only thing lost is the
spinner.

**What it cost.** From `next build` in the production image
(`docker build --target prod ./web`), First Load JS per route:

| Route | First Load JS |
|---|---|
| shared by every route | 105 kB |
| `/` — the parent's sign-in | 114 kB |
| `/children` | 109 kB |
| `/children/[pupilId]` | 109 kB |
| `/children/[pupilId]/[termId]` — the card | 114 kB |

So the one client component is **about 4 kB** over the shared baseline: that
is the whole of §8.5's cost for the spinner. The stylesheet is one file for
the entire portal, 25 kB raw and 6.0 kB gzipped, shared with the staff
screens. §8.5's 150 KB still has room, and the busiest staff route
(`/teacher/[classSubjectId]`, the score grid) is 121 kB.

These are JS-payload figures from the build, which is the denominator §8.5's
"150 KB first load" is normally read against. Milestone 12 measured something
different — total *transferred* bytes, 118 kB and 123 kB — so the two numbers
are not comparable and neither supersedes the other.

### D107 — `components/ui.tsx` stopped being a client component

It carried `"use client"`, which put the whole kit out of reach of the
parent's server-rendered pages: a `<Badge>` on a report card would have cost
a JavaScript chunk. Nothing in the file uses a hook, so nothing in it needs
the directive — a client page importing `Button` and handing it an `onClick`
still works, because the *page* is the boundary. That is what let the parent's
pages be rebuilt out of the same pieces as the staff screens instead of a
second set of hand-written ones.

### D108 — `lucide-react`, pinned

One icon library, as asked, and the only dependency this round adds (CLAUDE.md
rule 7 — the user named it). Pinned exactly, like everything else in
`package.json`. It tree-shakes per icon and its icons are plain SVG function
components, so the ones on the parent's server-rendered pages cost nothing at
all at runtime: they render to HTML on the server.

### D109 — `navigation.spec.ts`, and why it is a second spec

§8.0's shell and every route behind it are covered by a spec of their own
(`web/e2e/navigation.spec.ts`, 19 tests), separate from §10's journey, because
the two want different things from the database:

- The journey needs a **freshly seeded** one. A class publishes once, so a
  second run against the same stack fails at submit — correctly.
- This one needs only a *seeded* one, in any state. Which makes it the spec to
  reach for after a change to the interface, since that is exactly when the
  journey cannot run.

They are **independent** tests rather than a story, so one failure names one
broken route instead of stopping the rest.

Three things it found, all of them real:

**A drawer that would not close.** Tapping the sidebar link for the page you
are already on left the drawer covering that page. The close was driven by a
`usePathname()` effect, and the pathname does not change when you navigate to
where you already are. The drawer's links now close it on click as well; the
effect stays, because it is what handles the back button.

**A click that lands and does nothing.** The same flake D101 documents for the
sign-in button — the development Next server compiles a route on first request,
and a link is clickable before React has wired it. `clickThrough` in
`e2e/sign-in.ts` clicks, checks the URL moved, and tries up to three times. It
takes a locator *factory* rather than a locator, so a retry re-opens the drawer
the failed attempt closed, and it is bounded, so a genuinely broken link still
fails rather than hanging.

**Two bugs in my own test.** Matching a term by its badge (`/^seen$/`) when the
link's accessible name is "Third Term Report card and PDF Seen"; and
`page.goBack()` from a child's page, which lands somewhere that depends on
whether the access cookie happened to be stale and the session bounced through
`/api/session` (D89). The first matches on the subtitle every released term
carries, the second is a plain `goto`.

The helpers all moved to `e2e/sign-in.ts` — sign-in for both roles, the
sidebar, the retrying click, and finding a released term whichever of the test
parent's two children it belongs to.

### D110 — `NEXT_PUBLIC_API_URL` never reached the production bundle

Found while measuring navigation, and nothing to do with the redesign.

`docker-compose.prod.yml` has been passing `NEXT_PUBLIC_API_URL` as a build
arg since milestone 1. `web/Dockerfile`'s `builder` stage declared only
`ARG NEXT_PUBLIC_SITE_URL` — and an **undeclared build arg is silently
dropped**, so the value never reached `next build`. A `NEXT_PUBLIC_*` variable
is inlined into the client bundle at build time, so a production image shipped
`lib/api/client.ts`'s development fallback:

```ts
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://api.localhost:8080";
```

Every browser-side call from the staff screens would have gone to
`api.localhost` — which on the school's machines resolves to their own
loopback, so sign-in on the admin, teacher and head-teacher screens would have
failed outright on the first real deployment.

Nothing caught it because the two halves of the app reach the API differently
(A16): §8.5's parent pages are server-rendered and use `INTERNAL_API_URL`,
read at **run** time and always correct, while the staff screens call from the
browser. The E2E runs against the development stack, where the fallback
happens to be the right value.

Fixed by declaring both args in the builder stage. The comment there says why,
because the failure is invisible — the build succeeds and the bug ships.

**Worth doing before go-live:** a check that the built bundle contains the
expected API origin. One `grep` over `.next/static` would have caught this.

### D111 — The sidebar felt slow, and it was the development server

Reported as 2–4 seconds before a sidebar click did anything at all, including
the URL bar. Measured, three ways, as the time from the click to the URL
committing and then to the page's own `<h1>` being on screen:

| | first visit to a route | revisit |
|---|---|---|
| `next dev` (webpack) | **572–4990 ms** | 132–270 ms |
| `next dev --turbopack` | 672–815 ms | 241–298 ms |
| production build | **77–95 ms** | 87–133 ms |

The cause is `next dev` compiling each route the first time it is asked for —
the server's own log says so (`✓ Compiled /admin/subjects in 3.2s`) — and
`<Link>` does not prefetch in development, so every first visit pays it in
full. Production shows **no cold/revisit difference at all**, because the
chunks are built and prefetched.

The redesign made this *more* visible without making any page slower: §8.0 put
nine admin destinations one tap away, and D104 split six stacked panels and
five tabs into routes, so there are simply more routes to visit for the first
time. Each one is still ~100 ms in production.

**What changed:** `npm run dev` now passes `--turbopack`, which takes the worst
case from five seconds to under one. The cost is a one-off ~15 s cache build on
the first request after the server starts. `npm run dev:webpack` keeps the old
path, because "does this also happen on webpack?" is worth being able to answer
in one command.

**What did not change:** no application code. There was nothing to fix in it —
production was already an order of magnitude faster than the threshold where
anyone notices.

### D112 — Turbopack found a 404 boundary that was only working by luck

Switching `npm run dev` to Turbopack (D111) turned one navigation test red,
and the test was right.

`app/not-found.tsx` handles URLs that match no route — under either bundler,
checked both ways. But `(parent)/children/[pupilId]/page.tsx` calls
`notFound()` for a pupil id that is not one of this guardian's children, and
for that Next looks for the nearest `not-found.tsx` **boundary**: webpack
walked up to the root one, Turbopack rendered Next's own built-in "404 — This
page could not be found." instead.

So the root boundary was serving a nested `notFound()` by luck. The group has
its own now, `app/(parent)/not-found.tsx`, which is both bundler-independent
and the better page — the parent keeps their header and is one tap from their
children rather than being dropped onto a bare screen.

It stays **incurious**, like `services/parents.py`'s R12 message: nothing on
it distinguishes "no such child" from "not your child" from "not published
yet" from "held back for this pupil". That is the whole point of the test that
caught this, which asks for a well-formed id belonging to nobody and expects
the same page a stranger's child would produce.

The lesson is about the test, not the bundler: a boundary that resolves by
walking up a tree is worth asserting on, because the walk is an
implementation detail and it changed.

### D113 — Stat cards on the two dashboard homes

`/admin` and `/review` lead with a row of four coloured tiles. A KPI row of
stat tiles is the right form for a handful of current values — a one-bar bar
chart is the classic wrong answer — so there is no chart here and no
sparkline: there is no series to plot.

**What the colour means, and what it does not.** Colour is assigned by the job
it does, so a status hue is reserved for an actual *state* and a plain count
wears the brand hue:

| Tile | Tone | Why |
|---|---|---|
| Setup readiness / Waiting for you | green ↔ amber | a real state, and the one each person is here to act on |
| Classes approved, Returned to teachers | green / red, **neutral at zero** | a green tile reading `0` claims an achievement that has not happened |
| Pupils, Classes, Staff accounts, Remarks written | brand navy | counts; colouring them by value would spend the identity channel on nothing |

Three rules the component enforces rather than leaves to the caller:

- **The icon is required.** These are status-coloured, and a status colour
  must always ship with an icon and a label — colour-blind readers, greyscale
  print and `forced-colors` all lose the hue and none of them loses the word.
  The navigation spec asserts the words, not the colours, for that reason.
- **Text wears text tokens.** The value is `--foreground` and the label
  `--muted` on every tile, never the tone. Measured at 4.5:1 or better on all
  six tints in both themes; every icon glyph clears 3:1 on its chip.
- **No `tabular-nums` on the value.** Tabular figures give every digit the
  width of a zero, which at 28px makes `121` look gappy. Tabular stays where
  it earns its keep — the score grid and the tables, where columns must align.

**What they cost.** The head teacher's four come off `/review/queue`, which
the page already fetches: no extra request at all. The admin's three counts
are three small GETs (`/pupils?limit=1` for the total alone, `/classes`,
`/users`) on a screen one person opens a few times a term.

### D114 — The gold token failed contrast, and the check found it

Running the data-visualisation guidance's `contrast()` over the palette from
D102 turned up one failure: light-mode `--gold` at `#a8780c` read **3.52:1**
on its own chip and 3.92:1 on the surface. That is large-text-only, and
`Badge tone="gold"` sets small text — the house names on `/admin/classes`.

`#856009` is the lightest step that clears 4.5:1 against the surface, the
raised surface and its own chip (5.13 / 5.72 / 4.96). Dark-mode gold already
passed at 7.98:1 and is unchanged.

Worth stating plainly: this was shipped yesterday and I had not measured it.
The colour part of this work is computable, and the lesson is to compute it —
the other eleven pairs passed, which is exactly why eyeballing would not have
found the one that did not.

### D115 — Two bugs that would have broken the first production deployment

Found while answering "what do I need to do to deploy this?", by resolving the
production overlay and running the production image as the user it actually
runs as. Neither could show in development, where the `dev` stage runs as
root and the compose file mounts both stores.

**The backup volume was not mounted in production.**
`docker-compose.prod.yml` replaced the api service's volume list wholesale
(`volumes: !override`) and listed only `report_store`. `BACKUP_STORE` still
pointed at `/var/lib/portal/backups`, so every nightly and pre-publish dump
would have been written into the container's own filesystem and destroyed by
the next `docker compose up`. Meanwhile `docs/RUNBOOK.md` §3's restore reads
the named volume — which `postgres` still mounted, and which would have been
empty. §11 calls this data irreplaceable; D97 says the moment a
client/server mismatch must not be discovered is the restore. The same goes
for discovering there is nothing to restore.

**Neither store was writable by the user that writes to them.**
The prod stage runs as `appuser` (uid 10001). Docker initialises an empty
named volume from the image's directory at that path *including its
ownership*, and creates it **root-owned** when the image has no such
directory — which this image did not. Measured, on a fresh volume:

```
drwxr-xr-x 2 root root /var/lib/portal/reports
touch: cannot touch '/var/lib/portal/reports/probe': Permission denied
```

Worse without a volume at all: `appuser` could not even create
`/var/lib/portal`, so `backup.take()` would raise, `BackupFailed` would
propagate, and A35 — *a publish whose pre-publication dump fails is refused*
— means **no class could ever have been released**. The one safety net in
§11 would have been the thing that stopped the school using the system.

Both fixed: the Dockerfile now creates the two directories owned by
`appuser` before `USER appuser`, and the overlay mounts `backup_store`.
Verified by running the production image against fresh volumes as uid 10001
and taking a real dump — `PGDMP`, 138 kB, owned 10001, in the volume.

**The pattern worth remembering:** every one of these (this, D110's dropped
build arg) is a difference between the development and production
*composition*, not the application code, and the E2E suite runs against the
development stack so it cannot see any of them. §10's journey is not a
deployment test. Before go-live the production overlay deserves one run on a
throwaway host, end to end, including a publish and a restore.

### D116 — Sessions last as long as the refresh token, not the access token

Users reported being signed out "very frequently". §5.1's lifetimes were
never the problem — 30-minute access token, 30-day refresh token that slides
on every rotation — but three things meant the 30 days never applied:

**Staff were signed out 30 minutes after loading a page.** `AuthProvider`
refreshed once, on mount, and never again. When the access token expired,
every request — including the save a teacher had just typed — failed with
"Your session has ended", though the refresh cookie was good for weeks. Now
the provider renews two minutes before expiry, on waking (a laptop asleep
through its timer), and `lib/api/client.ts` renews and retries once on any
401. Concurrent callers share one `POST /auth/refresh`. A network failure or
a 5xx keeps the user and retries in 30 seconds; only a 401/403 signs out.

**Parents returning after half an hour saw the sign-in form.** `/` checked
only the 30-minute access cookie. It now bounces a stale session through
`/api/session` as the other parent pages already did (D89), which clears a
cookie it cannot renew and returns to `/`, so it cannot loop.

**Any innocent replay revoked the whole family.** Two tabs restored with the
browser, a double tap on 3G, a refresh whose response was lost — each
presents the same rotating cookie twice, and §5.1's reuse detection revoked
everything. A39 adds a 30-second grace window in `services/auth.py`: a token
rotated within it, in a family that still has a live token, gets a sibling
successor and an audit row marked `concurrent_rotation`. Logout, a password
change and earlier reuse all revoke the whole family, so the window can
never revive a session that was ended. The existing reuse tests now age the
rotation past the window first, which is what theft looks like.

**Not changed:** the lifetimes themselves, the in-memory access token, and
the cookie attributes. A parent who signs in once a term stays signed in
only if they visit within 30 days of their last visit — terms are longer
than that, so a parent will usually sign in again at each release. That is
§5.1's number; lengthening it (e.g. to 120 days for parents) is the school's
call and a one-key change, `REFRESH_TOKEN_DAYS`, though it applies to every
role.

### D117 — Create forms open in a dialog from a button at the top

Asked for: every admin page that creates something had its form at the
bottom, under a table that grows all term — the pupils form sat beneath five
hundred rows' worth of pages. Each page now has its create button(s) in the
page header and the form in a modal.

| Page | Buttons | After a save |
|---|---|---|
| Session & terms | New session, New term | closes |
| Grading & narrative | New scale version, Add phrase | closes |
| Subjects | Add subject | closes |
| Classes | Add class, Add house | closes |
| Pupils | Add pupil | **stays open**, keeps class and house, focus back on admission no. |
| Accounts | Create account | closes, so the one-time password (§5.1) is what the admin sees |

Pupils stays open because N8 makes it the typing-in screen: a whole class,
one after another, and closing after each would undo what the form's
"keeps the class and house" behaviour is for.

**`components/modal.tsx` is the native `<dialog>` with `showModal()`.** The
browser supplies the top layer, the inert page behind, focus containment,
focus return to the opener and Escape; no dependency was added. It lives
outside `components/ui.tsx` because it needs an effect and that file is kept
free of client code for §8.5's parent pages. Closing — Escape, the backdrop,
Cancel — never clears the form: the page owns the state, so a half-typed
pupil survives an accidental click outside.

**Each dialog has its own action, separate from the page's row buttons.**
Before, the create form's notices were also where *Retire*, *Make current*
and *Reset password* reported back, so moving the form would have taken
those messages with it into a closed dialog. Now a create error shows in the
dialog, the row buttons report on the page, and a create's success shows on
the page once the dialog closes.

**One bug fixed on the way.** The new-term form's select offered only terms
not yet created, but its state defaulted to `first`; once First Term existed
it displayed "Second Term" and submitted `first`, which the API refused. The
form now submits what the select shows.


### D118 — Caddy's healthcheck could never pass in production

Found on the first real deploy: `docker compose up -d --wait` sat for minutes
and then failed. The healthcheck in `docker-compose.yml` probes
`127.0.0.1:8080/healthz`, which is the development Caddyfile's only site.
`Caddyfile.prod` listened on 80 and 443 alone, so production Caddy was
unhealthy forever — whether or not the site worked.

`Caddyfile.prod` now has an `http://:8080` block that proxies `/healthz` to
the API and answers 404 to everything else. The healthcheck is unchanged and
still proves what it was written to prove: Caddy is up and can route to the
API. Port 8080 is not published in the production overlay, so the block is
reachable only from inside the host. Another D115: a difference between the
development and production composition that no test runs against.

### D119 — An admin adds a narrative section by name; the server picks its code

The Narrative sections panel could only edit rows that already existed. Its
empty state said "add them here", but there was nowhere to add one. The bulk
`PUT /narrative-sections` could create a section, but only if the caller chose
a code. The code isn't internal: `card.html` prints it. An ungrouped section
heads as "K. Label", and a group takes its letter from its members' codes
("A) Area of Curriculum"). A wrong code prints a wrong letter or splits a
block in two.

So `POST /narrative-sections` takes only a label and an optional group, and
`services/narrative.add_section` decides the rest:

- **An existing group** (matched case-insensitively) gives the group's letter,
  code `<letter>.<slug>`, placed after the group's last section.
- **A new group, or none** gives the next letter A–Z that no section uses,
  placed at the end.
- **Retired sections still hold their letters.** Last term's card prints J
  with its old meaning, so a new section must not reuse J.
- Every section's `display_order` is renumbered from zero, so a section
  inserted into a block pushes the rest down.

No schema change. The audit row is the new `narrative_section.created`.
`audit_log.action` is text, so the new value needs no migration. The dialog
refuses to submit while the table has unsaved edits, because renumbering would
make them stale.

### D120 — The teacher is chosen beside each subject on the class page

The class page showed the subject list in one panel and the teachers in a
second, "Who enters the scores". The second panel's dropdowns were
uncontrolled (`defaultValue=""`), and `GET /classes/{id}/subjects` didn't say
who was assigned. So every dropdown read "Choose a teacher…", even for a
subject that already had one. An admin couldn't tell from the page whether a
class was ready for score entry.

`ClassSubjectRead` now carries `teacher_user_id`, null until someone is
assigned. It's a response field only, read from `teaching_assignments`; the
schema doesn't change. The two panels are now one table: a "Taught" checkbox,
the subject, and a dropdown that shows the current teacher. A subject ticked
but not yet saved shows "Save the subject list to choose". A teacher can't be
assigned to a class-subject that doesn't exist yet. A deactivated teacher who
is still assigned stays in the dropdown, marked as deactivated, so the
dropdown never silently shows someone else.

The **Class teacher** dropdown at the top of the same page had the same fault:
it was uncontrolled, with nothing to read the current teacher from. The fix is
`GET /classes/{id}/class-teacher`, which returns this session's
`ClassTeacherRead`, or null when nobody is set. It is admin-only like the
`PUT`, and an unknown class returns 404. The dropdown now shows the current
class teacher, and offers "Choose a teacher…" only while none is set.

### D121 — Everything setup creates can be edited, and deleted only while unused

Before this, only subjects, terms and narrative sections could be edited, and
nothing could be deleted. A class typed as "Primay 4", a duplicate pupil or a
parent account with the wrong phone number stayed for good.

**The rule.** Anything an admin creates can be corrected. It can be
**deleted only while nothing depends on it**. Otherwise the API refuses with
a 409 that counts what is in the way and names the safe alternative: "This
pupil can't be deleted: it has 1 report card. Deactivate the pupil instead."
`services/removal.refuse_if_in_use` writes those sentences. The database's
foreign keys are the backstop, and `integrity_guard` turns a lost race into
the same kind of refusal. Counts only, never names, per CLAUDE.md.

| Record | Edit | Deleted only when | Otherwise |
|---|---|---|---|
| Account | name, email, phone, active | never used (no audit row in their name, no assignments) | deactivate |
| Pupil | every field, active | no scores, passages, attendance, growth or cards | deactivate |
| Class | name, order, active | no pupil enrolled, nothing recorded | deactivate |
| House | name | no pupil in it | move the pupils |
| Session | name, dates (terms must stay inside) | no terms or setup, not current | delete its terms first |
| Term | (already on its own page) | nothing recorded, not current | — |
| Subject | name, parent (plus retire, as before) | no class given it, no subjects under it | retire |
| Grading scale | never (§4.5: versions, not edits) | not active, no grade approved under it | make a new version |
| Narrative section | (as before) | nobody has written in it | retire |
| Phrase | text | always | — |

**What goes with a delete** is only the record's own configuration: a
class's subject list and teachers, a term's half terms and marks obtainable,
a pupil's enrolment and parent links, a section's phrases. Each confirm
dialog says so before the admin presses Delete.

**Decisions inside it:**

- **Role isn't editable.** A teacher turned into a parent would keep class
  assignments no parent may hold. A new account is the safe path.
- **Deactivating an account revokes its sessions**, as a password reset
  already did. Access tokens are refused on the next request anyway,
  because every request checks `is_active`.
- **An admin can't deactivate or delete their own account.** The service
  also refuses to remove the last active admin. That can't be reached
  through the API today, since the person acting is an active admin, but it
  stays as a backstop.
- **A signed-in account is "used".** Every sign-in writes an audit row in
  that person's name. The audit log must keep saying who did what, so the
  answer is deactivation.
- **A pupil's audit row names the changed fields, not their values.**

No schema change. Sixteen new routes, all admin-only, in
`test_setup_authz.py`'s table. `test_edit_delete.py` pairs each "deleted
when unused" case with a "refused when in use" case. On the web, every list
has Edit and Delete in the same place (`components/manage.tsx`). Delete
always confirms, and shows the server's refusal in the dialog in place of
the button. The roll gained "Show deactivated", so a pupil who has left can
be found and reactivated.

### D122 — Height and weight are optional; pg_dump 17 for Supabase

**Height and weight no longer block submission.** The school asked for
them to be optional. Before this, R10's gate listed "height and weight" for
any pupil without a growth record, so a class couldn't go to the head
teacher until every child had been measured. Each measurement was already
optional when saving; only the gate required them. The card still prints
whatever was recorded, and the progress page shows a badge for a pupil who
has measurements, with no warning for one who doesn't.

**The pre-publish dump failed with "pg_dump exited 1"** once production
moved to Supabase. Supabase runs PostgreSQL 17, and the image's 16 client
refuses a newer server. `PG_MAJOR` is now 17. A newer pg_dump reads older
servers, so the local `postgres:16` container is still covered.
`REQUIRE_PREPUBLISH_BACKUP=false` remains the documented way to publish
while the dump is broken (RUNBOOK). Supabase's own daily backups are the net
underneath it.

### D123 — A head teacher or an admin can teach; nobody approves a class they teach in

Asked for by the school: in a small school the head teacher, or the
administrator, also takes a class or a subject.

- **Who can be assigned.** `policy.TEACHING_ROLES`: teacher, head teacher,
  admin. Only a parent account is refused, for class teacher, subject
  teacher and narrative section alike.
- **What it grants.** Head teacher and admin hold the four teaching actions
  (enter scores, write narrative, record attendance and growth, submit).
  All four are **scoped**: `can_enter_scores` and the rest look for an
  assignment row naming the person, so an unassigned admin still enters
  nothing. `my_work` now filters by `teacher_user_id = me` explicitly,
  because a school-wide scope would otherwise list every class as "mine".
- **Who reviews.** Option 1a: nobody approves or returns a class they teach
  in, as class teacher or as subject teacher. `policy.review_refusal`
  decides. The head teacher sees such a class in their queue, marked "An
  admin decides", with the buttons replaced by the reason. An admin holds
  `REVIEW_CLASS` but may use it **only** on a class some head teacher
  teaches in, and their queue lists only those.
- **What this costs.** B2's separation of approve and publish, the two
  signatures of §4.9, no longer holds for those handed-over classes: the
  admin approves and then publishes them. Every other class still needs
  both people. `test_approve_and_publish_stay_in_different_hands` records
  the narrower rule.
- **Screens.** The teaching area now also serves head teachers and admins,
  and each has a "My teaching" link. Admins have a "Reviews" link. The
  class page's dropdowns list every staff account, with the role shown for
  non-teachers.

### D124 — Admission numbers are optional

The school doesn't use them. `pupils.admission_number` is nullable
(migration 0005). The unique constraint stays, so a number that *is* given
is still unique in the school, and Postgres lets any number of NULLs past
it. Blank is stored as NULL, so two blanks never collide. The card's PDF
key (§9) falls back to the pupil's id. Screens show "—", or leave the part
out of "number · class" lines (`joinParts`). Kept rather than dropped
(option 5a), so a school that wants them later loses nothing.

### D125 — A class teacher adds pupils; an admin approves each one

`POST /classes/{id}/pupils`, for that class's class teacher only
(`Action.PROPOSE_PUPIL`, scoped by `is_class_teacher_of`), creates the pupil
**inactive** with `pending_approval` set and enrols them in the class.
Inactive is what already keeps a pupil off every register, score sheet and
card, so nothing downstream needed a new filter. The flag says why, so a
pupil who has left is never confused with one waiting. Until approval only
that teacher sees them (option 3a), on the class's "Add pupils" tab. No
parent can be linked to them. The admin approves from the dashboard or the
Pupils page (`POST /pupils/{id}/approve`). Rejecting is the ordinary
delete, which always succeeds because nothing is ever recorded for a pupil
who was never active. Who proposed is kept in `pupils.proposed_by` (SET NULL
on delete). The house is the admin's to set.

### D126 — Parents can ask for an account; it can't sign in until approved

This reverses §5.1's "never self-registered", at the school's request, and
keeps what that rule protected:

- **Nothing is granted by signing up.** The account is a parent account,
  inactive and `pending_approval`. Every request refuses it, and children
  are still linked only by an admin, only after approval.
- **Sign-in says why**, but only once the password is right: "waiting for
  the school to approve it" (403). A wrong password gets the usual 401, so
  the message reveals nothing to someone who doesn't own the account.
- **The form can't be used to probe for numbers.** `POST /auth/register`
  answers 202 with the same sentence whether or not an account was made.
  An email or phone already in use is skipped silently.
- **It can't be used to flood the queue.** It shares login's per-IP rate
  limit and Argon2 cost.
- **Rejecting** deletes the account if it has never tried to sign in, so
  the person can apply again. Otherwise D121 keeps it, deactivated, because
  the attempts are on record in their name.

The admin dashboard has a "Waiting for your approval" panel for both D125
and D126. It is hidden when empty.

### D127 — Four CA tests, carried from the first half to the second

At the school's request, two changes to §1.2's sheets:

**CA Test 5 is retired.** `marks.CA_COLUMNS` is four tests. The sheets,
the card (its golden text was regenerated), the review and every request
shape lose the fifth column. The database column stays, in both
`result_entries` and `marks_obtainable`, so that an **approved** row keeps
the CA Test Total it was approved with. `ca_test_total` is generated over
all five, and nothing new is ever written to the fifth.

**The second half's CA Tests 1–4 are the first half's, locked.** One CA
score per test per term, typed once:

- `marks.ENTERED_BY_HALF` is what a teacher types: CA 1–4 and Mid Term Test
  on the first half, **Exam alone** on the second. `COLUMNS_BY_HALF` is
  still the shape of each sheet, for display and for the average.
- A first-half save copies CA 1–4 onto the pupil's second-half row
  (`results.carry_forward`), creating that row if needed, and recomputes
  its average. Every reader (grid, review, card, parent page) finds the
  values where it always did. A second-half save that sends a CA column is
  refused, and the grid renders those columns read-only, labelled "from 1st
  half".
- Marks Obtainable follows the same rule. A second-half row takes its CA
  maximums from the **matching** first-half row (same class, or
  school-wide), and anything sent for them is ignored. So a term configured
  per class needs per-class rows on both halves.
- A post-publication correction (R13) of a second-half CA test is refused:
  correct the first half, and the correction carries over and regrades the
  second-half row against its snapshot.
- "Entered" counts on a teacher's list count what was typed. On the second
  half that means only the Exam, since carried CA isn't a teacher's work.

**Existing data** (migration 0007) is changed only where no grade is frozen
(`grade_letter IS NULL`, the test `recompute_averages` uses). CA Test 5 is
cleared, second-half CA 1–4 are copied from the first half, and
second-half CA maximums are copied in terms with nothing approved. Approved
and published results are untouched. The migration can't be reversed, so
take a backup first, and run `python -m app.recompute_averages` afterwards,
because the stored averages of the changed rows are stale.

## D128 — The early-years progress report

**Decision.** Preparatory, Nursery and Kindergarten get the school's Nursery
Progress Report Form instead of the scored card. A class has a `report_type`
(`primary` or `early_years`), set by an admin on the Classes page.

- **The form's questions are narrative sections** tagged
  `report_type = early_years`: the same table, editor, completeness rule
  (R8), authorship (D15) and admin page as the primary sections, with a
  switch between the two sets. A class reads only its own type's sections.
- **They are created the first time any class is set to early years**, from
  the school's form (`services/early_years.STANDARD_SECTIONS`), and never
  again — after that they are the admin's to edit. Item I.1 was blank on the
  form and was left out, as the school asked. A heading inside a heading is
  written `Outer — Inner`; the report prints the outer once and numbers the
  questions (1. 2. under a heading, a. b. under a sub-heading).
- **The header** is the form's: Dominance (Right / Left / Not established)
  and Years in School, both typed by the class teacher every term, stored on
  `term_reports`. Birth date, class, teacher(s) and the report date come from
  the record.
- **Once per term**, through the same submit → approve → publish path. No
  subjects, scores, attendance, growth or comments are asked for; approval
  freezes no grades and needs no grading scale. Submission needs every
  question answered plus both header lines.
- **The report type is fixed once a term is submitted or approved**: a report
  written for one form must not be reprinted on the other. Create a new class
  instead.
- The PDF is `pdf/templates/progress.html`, titled **NURSERY PROGRESS REPORT
  FORM** for all three classes, as the school's form is; the parent page shows
  the same content.

Migration 0008 adds the two enum types and four columns; every existing class
and section is `primary`.

## D129 — Three CA tests; the Mid Term Test carries into the second half

**Decision.** At the school's request:

- **CA Test 4 is retired**, as CA Test 5 was (D127). Three CA tests remain.
  The column stays in both tables, unread, so approved rows keep the CA Test
  Total they were approved with. Migration 0009 clears it on rows not yet
  approved, and on Marks Obtainable in terms with nothing approved.
- **The Mid Term Test is typed on the first half and carried to the second**,
  maximum included, exactly as the CA tests are (D127): locked on the
  second-half sheet and form, and a change on the first half follows it.
  A value sent for it on the second half is ignored, not refused, the same
  as a CA test's.
- **It counts in the second half's Total Weighted Average.** The second-half
  sheet is now CA 1–3, Mid Term Test and Exam, and the average is all of
  them as a percentage of their marks obtainable (still the N3 placeholder,
  `grading._percentage_of_obtainable`). The card's second half prints a MID
  TERM TEST column before EXAM.

Migration 0009 also copies each first-half Mid Term Test (and CA 1–3) onto
the second-half row, in rows not yet approved. Their stored averages are then
stale: run `python -m app.recompute_averages` after it. Not reversible; take
a backup first.

## D130 — A written passage per subject, by its teacher

**Decision.** At the school's request, the primary card's curriculum block is
**one passage per subject the class is taught**, written by **that subject's
teacher** for the class. The non-curriculum sections (B to J, and anything an
admin adds) stay the class teacher's, as D15 had them. This reverses D15's
choice to keep curriculum areas apart from subjects.

- **The data.** `narrative_sections.subject_id` (migration 0010) marks a
  section as one subject's passage, one per subject per school. A class's
  sections are no longer every active section: `narrative.class_sections`
  returns the non-subject sections plus the passages of the subjects in the
  class's own list, at the head of the curriculum block, in the class's
  subject order. Every screen, R8's completeness check, R10's gate, review
  and the card use it.
- **Who writes.** The teacher on the subject's teaching assignment, and
  nobody else: not the class teacher, not an admin. **A subject with no
  teacher stays unwritten** (the school's choice), so the class can't be
  submitted; the progress list says "French (no teacher assigned)".
  `narrative_section_assignments` now applies only to non-subject sections;
  assigning a subject passage is refused.
- **The subject's teacher writes on a page of their own**,
  `/teacher/{classSubjectId}/narrative`, behind `GET`/`PUT
  /class-subjects/{id}/narrative`: one box per pupil, with the same autosave,
  drafts and phrase bank. The dashboard links to it beside each subject's
  sheets with "n of N written". The class teacher sees subject passages
  read-only on the pupil page, with the subject teacher's name.
- **The passage follows the subject.** It's created when the subject is
  offered to a class, renamed with the subject, deleted with an unused
  subject (refused once something is written). The admin can't rename,
  retire, delete or reassign it on the sections page.
- **The seven fixed areas are deleted** (English Language Arts … Physical
  Education), with their phrases and per-class assignments; the school
  confirmed none holds any writing in production. As a safeguard, migration
  0010 retires instead of deleting an area that does hold a passage. The seed
  no longer creates them.
- **An approved card keeps what it said.** Until approval the card prints
  the class's current sections; once the class is approved it prints the
  sections that hold text, retired or not. So a class approved before 0010
  still prints its seven areas, and a later re-render doesn't add empty
  subject passages.

Migration 0010 creates a passage for every scored subject, under the school's
"Area of Curriculum" heading and letter, and deletes the old areas. A deleted
area's code is free again, so the Mathematics passage becomes
`A.mathematics`. The downgrade removes the subject passages and anything
written in them, but can't bring the deleted areas back: restore from the
backup for that.

## D131 — A lead class teacher and assistant class teachers

**Decision.** At the school's request, a class may have more than one class
teacher a session: exactly one **lead** and any number of **assistants**.

- **What an assistant does**: everything the lead does — writes the
  narrative sections nobody else is assigned (primary and early years),
  records attendance and height & weight, writes the class teacher's comment
  and the early-years Dominance & Years lines, and proposes pupils —
  **except submit the class**. `policy.can_submit_class` asks for the lead;
  every other class-teacher check accepts either.
- **The card prints only the lead.** On the early-years form's
  "Teacher(s)" line, an assistant is left out even when a section is assigned
  to them; other assigned writers still print, as in D128.
- **Admin**: the class page sets the lead (the existing
  `PUT /classes/{id}/class-teacher`, which now means the lead) and adds or
  removes assistants (`GET /classes/{id}/class-teachers`,
  `POST /classes/{id}/assistant-class-teachers`,
  `DELETE /classes/{id}/assistant-class-teachers/{teacher_id}`). An
  assistant needs a lead first; the lead is replaced, never removed; an
  assistant chosen as lead stops being an assistant, and the old lead is
  dropped rather than demoted. Removing an assistant keeps what they wrote.
- The setup checklist's "Every class has a class teacher" now asks for a
  lead.

Migration 0011 adds `class_teachers.is_lead` (every existing row is a
lead), replaces the one-per-class-per-session constraint with one row per
teacher, and adds a partial unique index allowing one lead per class per
session. Its downgrade deletes the assistants.

## D132 — Phrases filled in from the pupil's record; sex required to submit

**Decision.** At the school's request:

- **The phrase bank's placeholders are filled for the pupil** when a teacher
  opens the phrases: `{name}` becomes the first name, and `{he}`, `{his}`,
  `{him}` (and their capitalised forms) become he/his/him or she/her/her
  from `pupils.sex`. Any other placeholder (`{topic}`, `{grade}`, …) is left
  for the teacher. Done on the server (`narrative.fill_phrase`, through
  `GET /phrases?pupil_id=`), so every picker — a pupil's narrative, a
  subject's passages and the class teacher's comment — fills the same way.
  Phrases are stored with their placeholders; the admin's phrase bank shows
  them raw.
- **A class can't be submitted while any pupil's sex isn't recorded.** It is
  an outstanding item on the progress page ("sex not recorded"), for primary
  and early-years classes alike, whether or not a phrase was used. An
  administrator sets it on the pupil's record; a teacher proposing a pupil
  can set it too.

No schema change: `pupils.sex` already existed, optional.

The school's own list is in `seed/phrase_bank.txt`, loaded by
`python -m app.import_phrases` (`--dry-run` first). It maps each heading to
a card section by label; the mapping is `import_phrases.PLACES`.

## D133 — Times school opened may change after attendance is entered

**Problem.** Migration 0003's `term_attendance_consistency` trigger refused a
new `terms.times_school_opened` that recorded attendance would no longer add
up to. Nothing in the service checked first, so the trigger's error reached
the browser as a bare 500 ("Failed to fetch"). Worse, once any attendance was
in, the figure could never be corrected: a teacher's rows must add up to the
current figure, and attendance can't be cleared.

**Decision.** At the school's request, the figure may change; attendance
that no longer adds up is flagged instead.

- Migration 0012 drops the term-side trigger. `attendance_bounds` stays, so
  every row a teacher saves must still add up to the term's figure (R9).
- The submission gate (R10) treats a pupil whose present + absent no longer
  equals the figure as incomplete: "attendance no longer adds up to the times
  the school opened". The progress page shows "attendance doesn't add up".
  The class teacher re-enters it against the new figure.
- **Refused:** a change that would leave attendance out of step in a class
  already submitted or approved this term, since nobody can correct a locked
  class (R14). It is a 409 saying how many such classes; the head teacher
  returns a submitted class first. An approved class keeps its figure.

## D134 — The school's logo

**Decision.** The school supplied its logo (`web/public/self-starters_logo.jpg`,
kept as the source). From it, cropped and with the white paper made
transparent (the logo's own colours are untouched):

- `web/public/logo.png` — the whole logo, for the sign-in, front and
  not-found pages.
- `web/public/logo-mark.png` — the mark alone (the stacked blocks and the
  hand), for the sidebar, the drawer and the parent header, beside the
  portal's name.
- `web/app/icon.png` and `web/app/apple-icon.png` — the mark as the browser
  tab icon and the home-screen icon, through Next's file conventions.
- `api/src/app/pdf/templates/logo-mark.png` — the mark at the left of the
  printed card's and progress report's masthead, inlined as a data URI so
  the PDF is still self-contained and byte-identical on regeneration (§9).

`Crest` in `components/ui.tsx` is still the one place the web draws it. On
screen the logo sits on a white tile in both themes: it was drawn for paper,
and its grey lettering and brown hand fade into the dark theme's surface.

On the card the masthead is a three-column grid (mark, titles, an empty
balancing column) rather than an absolutely positioned image: positioning
made WeasyPrint paint the titles last, which moved them to the end of the
card's extracted text. The golden files gained only a blank line.

Not changed: the colour scheme (A38's navy and gold) and the name the
portal prints, "Self-Starters House Montessori School", although the logo
reads "Self-Starters House Nursery and Primary School".

## D135 — Report card fixes: the score table, the cache, grades and roll before approval, no House

At the school's request, after checking printed cards:

- **The score table's rows.** They were ordered by each subject's own
  display order and name, so a group's subjects (English's) could be split up
  by other subjects. The heading's cell spans the rows after its first child,
  so every row inside that span that wasn't in the group took an extra cell
  (Geography printed under CA TEST 1, its scores one column right), and a
  child past the span lost its cell (printed in the heading's column). A
  group's subjects now sit together where the heading's display order puts it
  (`reportcard._grouped`), and a group's first row always opens the rail cell,
  even if the heading's name can't be read.
- **The cache.** `cards.card_pdf` stored a card under
  `{admission}-{version}.pdf` with a version from `pdf_object_key`, which
  nothing ever set, so the version was always 1 and **a card's first render
  was served for good**. A card an admin checked before submission, approval
  or publication went to parents with no No. in Class, grades or date, and
  with any score corrected since still wrong. The version in §9's key is now
  the first 12 hex digits of a SHA-256 of the card's HTML. The HTML is built
  on every request and the PDF only for HTML not seen before; same data, same
  file (§9), and a change is a new file with the old one kept (R13).
  `Card.version` and `_next_version` are gone; `pdf_object_key` is unused.
- **Grades before approval.** R4 says before approval a grade comes from the
  active scale; the card printed an empty GRADES column instead. Rows not yet
  approved now print the active scale's letter for their stored average;
  approved rows keep their snapshot (rule 6).
- **No. in Class before submission** is the class's roll, as the progress page
  counts it. Submission still records the figure, and that is what prints
  after.
- **House** is no longer printed on the card or the parent's on-screen card.
  The data and the staff review page keep it.

### D136 — A subject with only blank rows can be removed from a class

Narrows D44. Removing Arabic from Primary 1 was refused with "Scores have
already been entered" when none had been: the score grid's autosave writes a
row per pupil as soon as a sheet is saved, blank or not, and D44 refused on
any row. Its advice, retire the subject, didn't help either: retiring only
stops a subject being offered to more classes, school-wide, and leaves it on
the classes that already have it.

`subjects.set_class_subjects` now refuses only when a row holds a score
(any score column, the retired CA Test 4 and 5 included) or when a term
with rows for that subject is no longer open to teachers (submitted or
approved), since those sheets must stay as the head teacher reviewed them.
Otherwise the blank rows are deleted with the offering. When scores do
exist, the message says to clear them on the score sheet first instead of
suggesting retirement.

### D137 — The card loses its heading column and its return line

At the school's request:

- **The Cognitive Ability table's first column is gone.** It carried a
  group heading (English) as stacked letters down its sub-rows, 4mm wide.
  The sub-rows still print together (D135); the heading is no longer
  printed. The parent's on-screen card, which prefixes each sub-row with
  the heading instead of a column, is unchanged.
- **The subject column is 48mm**, from 30mm, so a name of about thirty
  capitals (the school's longest, "Physical/Health Education", is 27) fits
  on one line. A longer name wraps at a space rather than printing over
  the scores beside it.
- **"Please return this card to the School on … when next term begins"**
  is no longer printed on the card or the parent's on-screen card. The
  calendar's *Card returned on* date and `return_date` stay, unused by the
  card, so nothing is lost if the school wants the line back.

### D138 — Position removed; the card gets colour and larger type

At the school's request:

- **Position (In grades) is gone** from the printed card, the parent's
  on-screen card and the head teacher's review screen. `position_text`
  stays in the data and the API, unused, so nothing is lost if the school
  wants it back; rule 5 (no ranking) is untouched. The header is now two
  columns of three: Name, Class, No. in Class | Date, Year/Session,
  Overall Percentage.
- **The PDF takes the logo's colours.** Rose (#a8456f, the logo's pink
  darkened until white text on it reads comfortably), pink and charcoal:
  rose table headings with white text, a blush identity box and footer,
  pink rules under the masthead and beside each section title, zebra rows,
  a shaded Marks Obtainable row and a ruled Grand Total. The growth table's
  empty first column is gone.
- **Larger type, for older parents reading on phones.** Body 7.5pt → 10.5pt,
  the score table 6.3pt → 9pt (headings 5.8pt → 7.5pt), the masthead
  12pt → 15pt. To fit, the score table uses the automatic layout instead
  of a fixed one: a figure never breaks across lines, a heading breaks only
  between words, and subject names stay on one line (D137). Checked against
  a worst-case third-term card (three cumulative columns, four-digit grand
  totals, "Physical/Health Education"): it fits the page width.
- **The on-screen card** uses the portal's own colours (navy and gold), not
  the PDF's pink, so it works in the dark theme: a navy masthead, cards
  for each section, large attendance and growth figures, grade badges, a
  shaded totals row, and a subject column that stays put while the figures
  scroll sideways on a phone. Text is a size up throughout (16px body).

### D139 — The first half's average is out of 50 and ungraded

At the school's request, a partial answer to N3:

- **Mid Term Ave. is out of 50.** `grading.mid_term_average` is the pupil's
  marks as a share of the marks obtainable, scaled to 50 rather than 100
  (`MID_TERM_AVERAGE_OUT_OF`). The second half's Total Weighted Average is
  unchanged, still a percentage.
- **The first half carries no grade.** The bands describe 0-100, so a
  letter read from a figure out of 50 would be wrong. One rule,
  `grading.is_graded(half)`, is asked by every place a grade is decided or
  shown: the score sheet's live grade, the review screen, the approval
  snapshot (first-half rows get neither a letter nor a scale), the R13
  correction path (which clears a letter a first-half row was given before
  this) and the card. The first-half card has no GRADES column and no key;
  the parent's on-screen card hides its Grade column (`graded: false` on
  the card's API).
- **The Marks Obtainable row** now prints CA Test Total's maximum (the CA
  tests' maxima added, as its score is the sum of theirs) on both halves,
  and Mid Term Ave.'s 50 on the first. Total Weighted Average's stays blank:
  nothing says what it is out of.
- **Stored averages.** Rows saved before this hold the old out-of-100
  figure. `python -m app.recompute_averages` rewrites the unapproved ones as
  before. Approved first-half rows are still skipped by default, because
  moving them changes cards that may be published; the new
  `--approved-first-half` flag moves them and clears their letter, on the
  school's say-so. Snapshot counts (`graded`) now count second-half rows only.

### D140 — A watermark, and the PDF viewed before it is saved

At the school's request:

- **A muted watermark.** The full logo sits at the centre of every page of
  the card and of the early-years report, 160mm wide at 8% opacity, as an
  `@page` background. The fading is baked into `pdf/templates/watermark.png`
  (made from `web/public/logo.png`), so the PDF carries one plain image. The
  logo's mark alone was used first, because the lettering sits behind the
  score table's figures; the school preferred the full logo. The card's
  shaded rows and boxes became translucent, so the watermark shows through
  them instead of being cut out.
- **View, then download.** The parent's card has two buttons: *View PDF*
  opens `/children/{pupil}/{term}/pdf`, which frames the file, and
  *Download PDF* saves it (`/api/reports/…?download=1`, an attachment).
  A browser with no built-in PDF viewer (`navigator.pdfViewerEnabled`
  false, which is most phones) can't show a framed PDF, so it gets an
  *Open the PDF* button for the phone's own viewer instead. Caddy lets
  `/api/reports/*` be framed by the same site (`SAMEORIGIN`); everything
  else stays `DENY`.
- **No more `blob:` addresses.** The admin's *printable card* panel fetched
  the PDF in JavaScript and opened a `blob:` URL, which had no real name and
  couldn't be saved once released after a minute. It now asks the new
  `GET /pupils/{id}/card/link` for the five-minute signed URL, previews it
  in a frame, and offers *Open in a new tab* and *Download* links to the
  real address. The signed download takes `?download=true` for an
  attachment. `requestBlob` is gone.

### D141 — The head teacher and the admin each approve any class

Undoes D123's review rule at the school's request. A head teacher who was
also a class teacher or subject teacher of a class was told "You teach in
this class, so you can't approve or return it. An admin decides on it
instead", and the school wants the head teacher to decide. It also asked
that admins be able to approve, as well as the head teacher.

- **The head teacher reviews every class**, taught in or not.
- **So does the admin.** D123 limited an admin to a class a head teacher
  taught in; now an admin approves or returns any class, and their
  *Reviews* queue lists every submitted class.
- `policy.review_refusal` refuses by role only; `teaches_in_class` is gone,
  as is the "An admin decides" badge.
- **Unchanged:** a head teacher or admin can still be assigned a class or a
  subject, and does that work through *My teaching* (the rest of D123).
- **The cost:** B2's separation of approving and publishing (§4.9's two
  signatures) now holds only when the head teacher approves: an admin can
  approve a class and then publish it alone. And whoever approves may have
  taught in the class. The school chose both knowingly; the audit log still
  records who approved and who published.

### D142 — Share and Download under the PDF; hour-long links; phones open the file

At the school's request:

- **Share and Download are the main actions**, as large buttons directly
  under the PDF, on the parent's *View PDF* page and in the admin's
  *printable card* panel (one component, `components/pdf-frame.tsx`). The
  admin panel's *Open in a new tab* link and its "These links last five
  minutes…" line are gone.
- **Share sends the file, not a link.** A parent's link works only while
  they are signed in, and a staff link is a signed URL that shouldn't
  travel, so the PDF itself goes to the device's share sheet (WhatsApp,
  email, …) through `navigator.share({ files })`. It is fetched when the
  viewer opens, because a phone allows sharing only straight from a tap.
  Where a browser can't share files (most desktops) only Download shows.
  The file is named after the pupil, term and half.
- **Signed links last an hour**, not §7's five minutes
  (`links.DEFAULT_TTL_SECONDS`), long enough to read a previewed card and
  then save or share it. Still short enough that a link copied elsewhere
  soon stops working.
- **Phones open the file instead of framing it.** Phone browsers show only
  the first page of a framed PDF, Safari on an iPhone included even though
  it reports a viewer. So a touch screen (`pointer: coarse`), or any
  browser with no PDF viewer, gets *Open the PDF*, which opens the
  device's own viewer showing every page. Drawing every page in the page
  needs a library (PDF.js, or server-side page images with pypdfium2); the
  school chose not to add one.

### D143 — Class teacher's and head teacher's signatures on the card

At the school's request, the card's two signature lines (and the early-years
report's) now carry real signatures. The school chose all three rules below.

- **An admin uploads them**, on the account page of each member of staff
  (*Accounts → Signature*). Staff can't set their own. A photo or scan is
  enough: `services/signatures.py` turns the paper transparent, crops to the
  ink, scales it to 160px tall and reprints it in one dark ink colour, so a
  pencil photo and a black scan look alike. The browser shrinks the picture
  to 1600px before sending it. Blank paper or a non-picture is refused with
  a reason.
- **Frozen at approval**, like the grades (§4.5). Approving a class records
  on `class_term_status` the lead class teacher's and the head teacher's
  signatures in use then, and an approved class's cards print exactly those.
  A new upload or a removal only *supersedes* the old row (`signatures`,
  one current per person, migration 0013), so a published card never
  changes. Before approval the card, which only staff see then, prints the
  current ones.
- **The head teacher's line is the head teacher's**, whoever pressed
  Approve (D141 lets an admin approve). With more than one active head
  teacher account, the longest-standing one's.
- **The class teacher's line is the lead's.** An assistant's never prints,
  matching D131.
- **Classes approved before this** froze nothing and print blank lines.
  `python -m app.sign_approved` fills in the current term's approved
  classes that have no signature frozen at all (RUNBOOK §5). It is run on
  purpose, because it changes cards that may be published.
- **Stored in Postgres**, as `bytea` (tens of kilobytes each), so §11's
  backup already covers them and there is no file store to keep in step.
- **Pillow**, which does the cleaning, is not a new dependency: WeasyPrint
  already requires and installs it. It is not pinned separately in
  `pyproject.toml`, so a WeasyPrint that ever dropped it would fail
  `test_signatures.py` loudly.
- The PDF cache key is a hash of the rendered HTML (D135), so a card whose
  signatures change gets a fresh PDF with no cache rule of its own.

### D144 — Signatures cropped to the ink, and printed larger

The school found real uploads cropped loosely and printing small. A phone
photo brings uneven light, a hand's shadow, the table's edge and sometimes
ruled paper, and D143's single brightness threshold counted those as ink, so
the "crop" was most of the photo with the signature small inside it.

- **Only thin dark marks count as ink.** A morphological closing (brightest
  nearby, then darkest, over 17px at a 1200px working size) paints over a pen
  stroke but leaves a shadow, a gradient or an edge where it was; the
  difference is the strokes alone. Darkness is measured on each pixel's
  brightest channel, so light-blue rules and a red margin read as paper.
- **The crop is the main cluster of ink.** Specks are filtered out, the outer
  3% of the photo is ignored, and ink more than 12% of the photo away from the
  largest cluster (a stray dot) is left out. A mark smaller than 4% of the
  photo is not a signature.
- **Stored at 240px tall**, and cleaned off the event loop (about a second).
- **Printed larger:** the signature now sits *above* its line with the
  caption beneath, 19mm tall and as wide as its half of the card allows,
  instead of 11mm beside the label. The early-years report matches.
- **Already uploaded signatures must be uploaded again**: only the cleaned
  copy was kept. `sign_approved --replace` moves the term's approved classes
  on to the new uploads (RUNBOOK §5). It changes published cards, so it
  isn't the default.
- Tested on a synthetic photo with all of the above, plain and lined.
