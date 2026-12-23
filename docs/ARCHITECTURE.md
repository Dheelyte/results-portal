# School Results Portal — Architecture & Build Specification

**Client:** Self-Starters House Montessori School
**Built by:** HSD Technologies
**Audience:** the coding agent building this system
**Revision:** v2, 11 October 2026 — rewritten against photographs of the school's
physical report card. Supersedes v1, which described a simpler card that the
school does not use.

> **Before building anything, read `docs/CARD-FINDINGS.md`.** Eight questions in
> it are unanswered, and four of them change this schema. Sections below marked
> **⚠ UNCONFIRMED** are the author's reading of a photograph, not a decision the
> school has made. Build the confirmed parts; stop at the marked ones and ask.

---

## 0. Read this first

This is a **primary school results portal** for a Montessori school. Roughly
300–600 pupils, 20–40 staff, ~400 parent accounts. Peak concurrency is a few
hundred parents on the evening results are released, three times a year.

That scale drives every decision below. **Build a boring monolith.** No
microservices, no event bus, no Kubernetes, no CQRS, no GraphQL. A single
FastAPI application, a single Postgres database, a Next.js frontend, deployed as
containers on one host. If you find yourself reaching for infrastructure, you
have misread the problem.

The hard parts of this system are **not** scale. They are:

1. Correctness of computed scores (a wrong grade on a report card is a crisis).
2. Authorization (a teacher must never see another class; a parent must never
   see another family's child).
3. Workflow state (who can change what, at which stage).
4. Reproducing the school's existing report card faithfully — it is a dense,
   two-part document and the school will compare your output to it line by line.
5. The sheer volume of writing the card demands of teachers. See §8.2.

---

## 1. Domain

### 1.1 Academic structure

- A **school** runs **academic sessions** (e.g. 2026/2027).
- Each session has three **terms** (First, Second, Third).
- Each term has two **assessment periods**: First Half Term and Second Half Term.
  Each produces its own sheet with its own columns. This is the single most
  important structural fact about this system.
- Pupils are **enrolled** into a **class** for a session (e.g. "Primary 4").
- Each pupil belongs to a **house**.
- Each class **offers** a set of **subjects**, some of which are grouped under a
  parent heading (English contains five sub-subjects).
- Each class-subject is **assigned to a teacher** for that session.
- Each class has one **class teacher** per session.

### 1.2 The score sheet

Columns differ by half term. Both photographed sheets are headed **third term**.
**Assumption A1 (§14):** first and second term use these same two layouts with
the same columns. Not yet verified against a first-term sheet.

**First Half Term**

| Subject | CA Test 1 | CA Test 2 | CA Test 3 | CA Test 4 | CA Test 5 | CA Test Total | Mid Term Test | Mid Term Ave. | Grade |
|---|---|---|---|---|---|---|---|---|---|

**Second Half Term**

| Subject | CA Test 1 | CA Test 2 | CA Test 3 | CA Test 4 | CA Test 5 | CA Test Total | Exam | Total Weighted Average | 2nd Term Ave. | 1st Term Ave. | Annual Scores (Ave.) | Grade |
|---|---|---|---|---|---|---|---|---|---|---|---|---|

Both sheets carry a **Marks Obtainable** row above the subjects, giving each
column's maximum, and a **Grand Total** row beneath them.

**⚠ UNCONFIRMED:** the actual maxima, the formula behind *Total Weighted
Average*, and how *1st/2nd Term Ave.* and *Annual Scores (Ave.)* are derived.
The requirements gathered in September said CA 40 / exam 60; the card's
structure neither confirms nor contradicts that. Do not hard-code any formula
until the school answers. Put all of them in `services/grading.py` behind named
functions so one edit changes the system.

### 1.3 Grading scale — as printed on the card

| Grade | Meaning | Range |
|---|---|---|
| A+ | Excellence | 90–100 |
| A | Very Good | 80–89 |
| B+ | Good | 70–79 |
| B | Fairly Good | 60–69 |
| C | Average | 50–59 |
| D | Below Average | 40–49 |
| E | Weak | 0–39 |

**⚠ UNCONFIRMED:** this contradicts the six-band scale (A 75+, no plus grades)
the school approved in September. Seed the card's scale, because it is what is
printed, and confirm before launch. The versioned design in §4.5 exists exactly
because this kind of disagreement happens.

### 1.4 Report card contents

**Header:** Date · Name of Pupil · Overall Percentage · Position (In grades) ·
Class · Year/Session · No. in Class · House

**1. Attendance Record:** Times School Opened · Times Present · Times Absent ·
Times Collected Late

**2. Health and Physical Growth:** Height beginning and end of term (m) ·
Weight beginning and end of term (kg)

**3. Cognitive Ability:** the score table of §1.2

**Assessment pages** — ten free-text narrative sections:

| Code | Section |
|---|---|
| A | Area of Curriculum: English Language Arts, Mathematics, Science, Social Studies, Computer Skills, Art & Music, Physical Education (seven sub-blocks) |
| B | Work/Study Habits |
| C | Attendance/Tardiness |
| D | Attitude |
| E | Classroom Behaviour |
| F | Outside Behaviour |
| G | Character Development |
| H | Peer Relations |
| I | Personal Development |
| J | Performance |

**Footer:** Class Teacher's Comment + signature · Head Teacher's Comment +
signature · Parent's Name + signature. (The paper's "Please return this card
to the School on ______ when next term begins" was dropped at the school's
request, D137.)

Note the narrative section A uses **seven coarse curriculum areas**, which are
not the same list as the eighteen scored subjects. Both lists must exist.

**Count: sixteen, not seventeen.** Seven curriculum areas under A, plus B
through J, is 7 + 9 = 16 written passages per pupil per term. Earlier revisions
of this document said seventeen throughout and sized the teacher workload at
510 passages for a class of 30; the correct figures are sixteen and 480. The
photographs are the authority here and they show sixteen. See
`docs/DECISIONS.md` D27.

*Position (In grades)* is no longer printed (D138): the school asked for the
field to be removed. `position_text` stays in the data, unused by the card.
**Never compute a rank** still holds.

### 1.5 Subjects

Scored subjects, in card order:

- **English** *(group heading, carries no scores of its own)*
  - Language Arts
  - Structure
  - Compr. & Poetry
  - Spelling & Reading
  - Creative Writing
- Mathematics
- Cultural Studies
- Geography
- History
- Science
- Social Studies
- Home Economics
- Computer
- Creative Art
- Penmanship
- Yoruba
- French
- Physical/Health Education

The card leaves blank rows for additions, so the list must be admin-editable and
the display order must be configurable.

### 1.6 Workflow

```
Admin sets up term and both assessment periods
      ↓
Teachers enter scores                        (per class-subject, per half term)
      ↓
Class teacher writes the ten narrative sections, attendance, growth
      ↓
Class teacher submits class                  (blocked until everything is complete)
      ↓
Head teacher reviews → approves, or returns with a note
      ↓
Admin publishes                              (whole class, or hold back individuals)
      ↓
Parents view / download PDF / acknowledge
```

After publication, **only the admin** may change a result, and every change
records actor, timestamp, before/after values, and a reason.

---

## 2. Technology stack

| Layer | Choice | Notes |
|---|---|---|
| Backend | Python 3.12, FastAPI | async throughout |
| ORM | SQLAlchemy 2.0 (async) + asyncpg | typed `Mapped[]` style, no legacy Query API |
| Migrations | Alembic | every schema change ships as a migration |
| Validation | Pydantic v2 | separate `Create` / `Update` / `Read` schemas |
| Database | PostgreSQL 16 | single database, no sharding |
| Frontend | Next.js 15 (App Router), TypeScript, Tailwind | server components by default |
| PDF | WeasyPrint + Jinja2 | HTML/CSS template → A4 PDF |
| Auth | Application-managed JWT, Argon2id hashing | see §5 |
| Object storage | S3-compatible (Cloudflare R2) | generated PDFs, pupil photos, school logo |
| Container | Docker + Docker Compose | api, web, postgres, caddy |
| Tests | pytest + pytest-asyncio, Playwright for E2E | real Postgres in tests, not SQLite |

### 2.1 Deliberate exclusions

Do not introduce these without being asked:

- **Keycloak.** HSD uses it elsewhere, but for ~450 accounts in one school it is
  operational overhead with no payoff. Application-managed auth is correct here.
- **Celery / Redis queue.** PDF generation for one pupil takes well under a
  second. Generate on demand, cache the artifact. If bulk generation for a whole
  class becomes slow, add `arq` then — not now.
- **AWS Lambda.** WeasyPrint has native binary dependencies and the workload is a
  stateful Postgres app. Containers on a single host are cheaper and simpler.
- **A rich text editor** for the narrative sections. Plain textarea with a
  character count. The PDF is plain text; a WYSIWYG would promise formatting the
  card cannot render.

### 2.2 Multi-tenancy

Carry a `school_id` column on every tenant-scoped table from the first migration,
and filter every query by it. Seed exactly one school.

Do **not** build tenant management UI, subdomain routing, or per-tenant config
screens. The column alone is cheap now and saves a painful migration if HSD
sells this to a second school. Everything beyond the column is speculative.

### 2.3 Configuration, not code

**Standing rule** (`docs/DECISIONS.md`, D14). Everything the school can change
is a row in the database, edited through the platform. Nothing in that set may
be a compiled-in constant that drives behaviour.

*Seeded* initial data is fine — the school should not meet a blank screen on day
one — but every seeded value must be editable afterwards. So §1.5's subject
list, §1.3's grade bands and §4.6's narrative sections all ship as seed rows.

None of these may exist anywhere in the codebase:

- a `CURRENT_TERM` constant — the active term is `terms.is_current`, set by an
  admin
- a hardcoded set of specialist subjects — a flag on the row, set by an admin
- an enum or literal list of subject names
- grade bands in Python — they are `grading_scales` and `grade_bands` rows
  (§4.5), versioned precisely so the school can change them

Seeding must be idempotent and must never re-assert a value the school has
since edited.

---

## 3. Repository layout

```
results-portal/
├── CLAUDE.md
├── docker-compose.yml
├── docker-compose.prod.yml
├── Caddyfile                    # dev reverse proxy
├── Caddyfile.prod               # prod reverse proxy, TLS
├── .env.example
├── .github/workflows/ci.yml     # lint, migrate, test on every push
├── docs/
│   ├── ARCHITECTURE.md          # this file
│   ├── CARD-FINDINGS.md         # open conflicts — read before building
│   ├── DECISIONS.md             # append an entry whenever you decide something
│   ├── RUNBOOK.md               # §11: backups, the restore drill, the E2E
│   └── report-card/             # photographs of the physical card
│       ├── first-half-term.{jpg,HEIC}      # HEIC is the original
│       ├── second-half-term.{jpg,HEIC}
│       ├── narrative-page-1.{jpg,HEIC}
│       └── narrative-page-2.{jpg,HEIC}
├── api/
│   ├── pyproject.toml
│   ├── alembic/versions/
│   ├── src/app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── routers/
│   │   ├── services/
│   │   │   ├── academic.py      # sessions, terms, half terms, classes, houses
│   │   │   ├── subjects.py      # subject tree, offerings, teacher assignment
│   │   │   ├── marks.py         # the Marks Obtainable row
│   │   │   ├── pupils.py        # the roll and enrolment
│   │   │   ├── accounts.py      # accounts, resets, the guardian link
│   │   │   ├── grading.py       # every formula and the grade bands
│   │   │   ├── results.py       # score entry: R1, R7, the sheet, the bulk save
│   │   │   ├── narrative.py     # sections, authorship, phrase bank, the passages
│   │   │   ├── wellbeing.py     # attendance (R9) and growth
│   │   │   ├── reports.py       # the term report's own fields
│   │   │   ├── submission.py    # R10's gate and §8.3's progress page
│   │   │   ├── review.py        # §8.4, and §4.5's grade snapshot
│   │   │   ├── publication.py   # R12, R13, and the entry lookup R13 needs
│   │   │   ├── parents.py       # R12's message, and the parent's read path
│   │   │   ├── auditlog.py      # reading §4.9's log
│   │   │   ├── reportcard.py    # §9's card, assembled for the template
│   │   │   ├── cumulative.py    # R5's term and annual averages
│   │   │   ├── cards.py         # render, cache, sign (§9, §2.1)
│   │   │   ├── setup.py         # the term readiness checklist
│   │   │   ├── workflow.py       # R14's state machine
│   │   │   ├── cumulative.py    # term and annual averages
│   │   │   ├── reportcard.py    # assembles the full card payload
│   │   │   ├── errors.py        # domain errors, mapped to status codes once
│   │   │   └── audit.py
│   │   ├── recompute_averages.py  # R3's backfill, never touches an approved row
│   │   ├── auth/
│   │   ├── authz/
│   │   ├── pdf/
│   │   │   ├── templates/       # card.html, card.css — the photographs
│   │   │   ├── render.py        # Jinja2 → WeasyPrint, reproducibly
│   │   │   ├── storage.py       # §9's object key; R2's seam
│   │   │   └── links.py         # the five-minute signed URL
│   │   ├── backup.py           # §11's pg_dump, nightly and pre-publish
│   │   └── seed/
│   └── tests/
└── web/
    ├── app/
    │   ├── not-found.tsx        # incurious by design: R12 again
    │   ├── (staff)/             # one AuthProvider for all of it (D100)
    │   │   ├── (signin)/
    │   │   │   ├── login/
    │   │   │   └── change-password/  # the must_change_password gate (§5.1)
    │   │   ├── admin/           # setup checklist, subjects, pupils, audit,
    │   │   │   ├── calendar/[termId]/      #   the term's two sheets
    │   │   │   ├── classes/[classId]/      #   subjects and teachers (D104)
    │   │   │   ├── accounts/[userId]/      #   a parent's children
    │   │   │   ├── assessment/             #   scale, sections, phrases
    │   │   │   └── publish/[classId]/[pupilId]/   # publish, then R13
    │   │   ├── teacher/         # [classSubjectId]: the grid,
    │   │   │   ├── narrative/[pupilId]/
    │   │   │   └── class/[classId]/        # five routes, not five tabs
    │   │   │       ├── narrative/ attendance/ growth/ comments/
    │   │   │       └── context.tsx         # the class, fetched once
    │   │   └── review/          # §8.4: the queue, and [classId]
    │   ├── (parent)/children/   # §8.5, server-rendered, one client component
    │   │   └── [pupilId]/[termId]/         # child, then the card (D104)
    │   └── api/
    │       ├── reports/         # the PDF download, server-side
    │       └── session/         # the one place the parent's session renews
    │   # every segment above also carries a loading.tsx (D105)
    ├── e2e/                     # §10's journey; playwright.config.ts beside it
    │   ├── full-term.spec.ts    #   needs a freshly seeded database
    │   ├── navigation.spec.ts   #   §8.0's shell and every route; re-runnable
    │   ├── smoke.spec.ts
    │   ├── sign-in.ts           # the two front doors, and the sidebar
    │   └── api.ts               # the bulk setup, through the real API
    ├── components/
    │   ├── ui.tsx               # the kit; NOT a client component (D107)
    │   ├── submit-button.tsx    # the one client component §8.5 allows (D106)
    │   ├── shell/
    │   │   ├── app-shell.tsx    # §8.0: the rail, the drawer, the header
    │   │   ├── staff-shell.tsx  # the session gate, once for three roles
    │   │   └── nav.ts           # what each role's sidebar holds
    │   ├── score-grid.tsx       # §8.1, both layouts from one DOM
    │   ├── narrative-form.tsx   # §8.2, sixteen sections and the phrase bank
    │   ├── class-records.tsx    # §4.7 attendance and growth, §1.6 comment
    │   └── class-progress.tsx   # §8.3, and R10's Send button
    └── lib/
        ├── api/                 # generated from the OpenAPI schema
        ├── auth.tsx             # the signed-in user, token in memory only
        ├── server/session.ts    # §8.5's web-side session (D89)
        ├── server/next-path.ts  # where a renewal may redirect (D91)
        ├── half.ts              # which of a term's two sheets (D92)
        ├── sign-in-message.ts   # a code, not a message from the URL (D94)
        ├── scores.ts            # R1's browser mirror, kept out of the component
        ├── scores.test.ts       # `npm test` — Node's own runner, no framework
        ├── attendance.ts        # R9's browser mirror
        ├── attendance.test.ts
        ├── drafts.ts            # localStorage drafts, keyed by sheet
        ├── use-autosave.ts      # every 20s and on blur; retry vs reject
        └── use-async.ts         # loading a resource, running an action
```

---

## 4. Data model

Primary keys are UUID v7. All timestamps are `timestamptz`, stored UTC, rendered
`Africa/Lagos`. All scores are `numeric(5,2)` — never `float`.

### 4.1 Identity and people

```sql
CREATE TABLE schools (
  id         uuid PRIMARY KEY,
  name       text NOT NULL,
  short_name text NOT NULL,
  address    text, phone text, email text, logo_url text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TYPE user_role AS ENUM ('admin','head_teacher','teacher','parent');

CREATE TABLE users (
  id                   uuid PRIMARY KEY,
  school_id            uuid NOT NULL REFERENCES schools(id),
  role                 user_role NOT NULL,
  email                citext,
  phone                text,
  password_hash        text NOT NULL,
  full_name            text NOT NULL,
  must_change_password boolean NOT NULL DEFAULT true,
  is_active            boolean NOT NULL DEFAULT true,
  last_login_at        timestamptz,
  failed_attempts      int NOT NULL DEFAULT 0,
  locked_until         timestamptz,
  created_at           timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT identifier_present CHECK (email IS NOT NULL OR phone IS NOT NULL)
);
CREATE UNIQUE INDEX ON users (school_id, email) WHERE email IS NOT NULL;
CREATE UNIQUE INDEX ON users (school_id, phone) WHERE phone IS NOT NULL;

CREATE TABLE houses (
  id        uuid PRIMARY KEY,
  school_id uuid NOT NULL REFERENCES schools(id),
  name      text NOT NULL,
  UNIQUE (school_id, name)
);

CREATE TABLE pupils (
  id               uuid PRIMARY KEY,
  school_id        uuid NOT NULL REFERENCES schools(id),
  admission_number text NOT NULL,
  first_name       text NOT NULL,
  middle_name      text,
  last_name        text NOT NULL,
  sex              text CHECK (sex IN ('M','F')),
  date_of_birth    date,
  house_id         uuid REFERENCES houses(id),
  photo_url        text,
  is_active        boolean NOT NULL DEFAULT true,
  created_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (school_id, admission_number)
);

CREATE TABLE guardian_pupils (
  guardian_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  pupil_id         uuid NOT NULL REFERENCES pupils(id) ON DELETE CASCADE,
  relationship     text,
  is_primary       boolean NOT NULL DEFAULT false,
  PRIMARY KEY (guardian_user_id, pupil_id)
);
```

### 4.2 Academic structure

```sql
CREATE TABLE academic_sessions (
  id         uuid PRIMARY KEY,
  school_id  uuid NOT NULL REFERENCES schools(id),
  name       text NOT NULL,              -- '2026/2027'
  starts_on  date NOT NULL,
  ends_on    date NOT NULL,
  is_current boolean NOT NULL DEFAULT false,
  UNIQUE (school_id, name)
);

CREATE TYPE term_number AS ENUM ('first','second','third');

CREATE TABLE terms (
  id                   uuid PRIMARY KEY,
  school_id            uuid NOT NULL REFERENCES schools(id),
  academic_session_id  uuid NOT NULL REFERENCES academic_sessions(id),
  number               term_number NOT NULL,
  starts_on            date NOT NULL,
  ends_on              date NOT NULL,
  times_school_opened  int CHECK (times_school_opened >= 0),
  next_resumption_on   date,
  card_return_on       date,             -- "return this card to the School on …"
  is_current           boolean NOT NULL DEFAULT false,
  UNIQUE (academic_session_id, number)
);

-- The structural key of this system: two sheets per term.
CREATE TYPE term_half AS ENUM ('first_half','second_half');

CREATE TABLE assessment_periods (
  id        uuid PRIMARY KEY,
  school_id uuid NOT NULL REFERENCES schools(id),
  term_id   uuid NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
  half      term_half NOT NULL,
  opens_on  date,
  closes_on date,
  UNIQUE (term_id, half)
);

CREATE TABLE classes (
  id          uuid PRIMARY KEY,
  school_id   uuid NOT NULL REFERENCES schools(id),
  name        text NOT NULL,
  level_order int  NOT NULL,
  is_active   boolean NOT NULL DEFAULT true,
  UNIQUE (school_id, name)
);

CREATE TABLE enrollments (
  id                  uuid PRIMARY KEY,
  school_id           uuid NOT NULL REFERENCES schools(id),
  pupil_id            uuid NOT NULL REFERENCES pupils(id),
  class_id            uuid NOT NULL REFERENCES classes(id),
  academic_session_id uuid NOT NULL REFERENCES academic_sessions(id),
  joined_on           date NOT NULL,
  left_on             date,
  status              text NOT NULL DEFAULT 'active',
  UNIQUE (pupil_id, academic_session_id)
);
```

### 4.3 Subjects, with grouping

English is a heading over five scored sub-subjects. A group row prints on the
card but holds no scores.

```sql
CREATE TABLE subjects (
  id                uuid PRIMARY KEY,
  school_id         uuid NOT NULL REFERENCES schools(id),
  name              text NOT NULL,
  parent_subject_id uuid REFERENCES subjects(id),
  is_group          boolean NOT NULL DEFAULT false,
  display_order     int NOT NULL DEFAULT 0,
  is_active         boolean NOT NULL DEFAULT true,
  UNIQUE (school_id, name),
  CONSTRAINT group_has_no_parent CHECK (NOT (is_group AND parent_subject_id IS NOT NULL))
);

CREATE TABLE class_subjects (
  id                  uuid PRIMARY KEY,
  school_id           uuid NOT NULL REFERENCES schools(id),
  class_id            uuid NOT NULL REFERENCES classes(id),
  subject_id          uuid NOT NULL REFERENCES subjects(id),
  academic_session_id uuid NOT NULL REFERENCES academic_sessions(id),
  display_order       int NOT NULL DEFAULT 0,
  UNIQUE (class_id, subject_id, academic_session_id)
);

CREATE TABLE teaching_assignments (
  id               uuid PRIMARY KEY,
  school_id        uuid NOT NULL REFERENCES schools(id),
  class_subject_id uuid NOT NULL REFERENCES class_subjects(id) ON DELETE CASCADE,
  teacher_user_id  uuid NOT NULL REFERENCES users(id),
  UNIQUE (class_subject_id)
);

CREATE TABLE class_teachers (
  id                  uuid PRIMARY KEY,
  school_id           uuid NOT NULL REFERENCES schools(id),
  class_id            uuid NOT NULL REFERENCES classes(id),
  academic_session_id uuid NOT NULL REFERENCES academic_sessions(id),
  teacher_user_id     uuid NOT NULL REFERENCES users(id),
  UNIQUE (class_id, academic_session_id)
);
```

A subject where `is_group = true` must never appear in `class_subjects` as a
scored row. Enforce in the service layer and test it.

### 4.4 Scores

```sql
-- The "Marks Obtainable" row. One row per sheet; per-class override optional.
CREATE TABLE marks_obtainable (
  id                   uuid PRIMARY KEY,
  school_id            uuid NOT NULL REFERENCES schools(id),
  assessment_period_id uuid NOT NULL REFERENCES assessment_periods(id) ON DELETE CASCADE,
  class_id             uuid REFERENCES classes(id),   -- NULL = all classes
  ca_test_1            numeric(5,2),
  ca_test_2            numeric(5,2),
  ca_test_3            numeric(5,2),
  ca_test_4            numeric(5,2),
  ca_test_5            numeric(5,2),
  mid_term_test        numeric(5,2),   -- first half only
  exam                 numeric(5,2),   -- second half only
  UNIQUE (assessment_period_id, class_id)
);

CREATE TABLE result_entries (
  id                   uuid PRIMARY KEY,
  school_id            uuid NOT NULL REFERENCES schools(id),
  assessment_period_id uuid NOT NULL REFERENCES assessment_periods(id),
  pupil_id             uuid NOT NULL REFERENCES pupils(id),
  class_subject_id     uuid NOT NULL REFERENCES class_subjects(id),
  ca_test_1            numeric(5,2) CHECK (ca_test_1 >= 0),
  ca_test_2            numeric(5,2) CHECK (ca_test_2 >= 0),
  ca_test_3            numeric(5,2) CHECK (ca_test_3 >= 0),
  ca_test_4            numeric(5,2) CHECK (ca_test_4 >= 0),
  ca_test_5            numeric(5,2) CHECK (ca_test_5 >= 0),
  ca_test_total        numeric(5,2) GENERATED ALWAYS AS (
                         CASE WHEN ca_test_1 IS NULL AND ca_test_2 IS NULL
                               AND ca_test_3 IS NULL AND ca_test_4 IS NULL
                               AND ca_test_5 IS NULL
                              THEN NULL
                              ELSE COALESCE(ca_test_1,0) + COALESCE(ca_test_2,0)
                                 + COALESCE(ca_test_3,0) + COALESCE(ca_test_4,0)
                                 + COALESCE(ca_test_5,0) END
                       ) STORED,
  mid_term_test        numeric(5,2) CHECK (mid_term_test >= 0),
  exam                 numeric(5,2) CHECK (exam >= 0),
  period_average       numeric(5,2),   -- Mid Term Ave. | Total Weighted Average
  grade_letter         text,           -- snapshot, written at approval
  grading_scale_id     uuid REFERENCES grading_scales(id),
  entered_by           uuid REFERENCES users(id),
  updated_at           timestamptz NOT NULL DEFAULT now(),
  UNIQUE (assessment_period_id, pupil_id, class_subject_id)
);
CREATE INDEX ON result_entries (assessment_period_id, class_subject_id);
CREATE INDEX ON result_entries (assessment_period_id, pupil_id);
```

Upper bounds are **not** `CHECK` constraints, because each column's maximum
comes from `marks_obtainable` and the school can change it per sheet. Validate
against that row in `services/results.py`, and reject out-of-range scores at the
API boundary with the applicable maximum in the error message.

`period_average` is computed by `services/grading.py` and stored, because the
formula is **⚠ UNCONFIRMED**. Keeping it in one named function means one edit
when the school answers; a recompute command backfills existing rows.

### 4.5 Grading scale — versioned, and why

```sql
CREATE TABLE grading_scales (
  id             uuid PRIMARY KEY,
  school_id      uuid NOT NULL REFERENCES schools(id),
  name           text NOT NULL,
  effective_from date NOT NULL,
  is_active      boolean NOT NULL DEFAULT true,
  created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE grade_bands (
  id        uuid PRIMARY KEY,
  scale_id  uuid NOT NULL REFERENCES grading_scales(id) ON DELETE CASCADE,
  min_score numeric(5,2) NOT NULL,
  max_score numeric(5,2) NOT NULL,
  letter    text NOT NULL,
  remark    text NOT NULL,
  sort_order int NOT NULL DEFAULT 0,
  CHECK (min_score <= max_score)
);
```

Seed the card's seven bands (§1.3). Grade letters are text, not an enum —
`A+` and `B+` exist, and the school may add more.

**The rule:** when a class is approved by the head teacher, write the resolved
`grade_letter` and `grading_scale_id` onto every result row.

If the school later changes a boundary, last term's printed cards must still say
what was printed. Recomputing would silently rewrite history, and a parent
holding a printed card would find it disagrees with the portal. Snapshot at
approval; never recompute a published grade. Before approval, compute on the fly
from the active scale.

### 4.6 Narrative assessment

```sql
CREATE TABLE narrative_sections (
  id            uuid PRIMARY KEY,
  school_id     uuid NOT NULL REFERENCES schools(id),
  code          text NOT NULL,     -- 'A.english_language_arts', 'B', 'C', …
  label         text NOT NULL,     -- 'English Language Arts', 'Work/Study Habits'
  group_label   text,              -- 'Area of Curriculum' for the A-block
  display_order int NOT NULL,
  is_active     boolean NOT NULL DEFAULT true,
  UNIQUE (school_id, code)
);

CREATE TABLE narrative_entries (
  id         uuid PRIMARY KEY,
  school_id  uuid NOT NULL REFERENCES schools(id),
  term_id    uuid NOT NULL REFERENCES terms(id),
  pupil_id   uuid NOT NULL REFERENCES pupils(id),
  section_id uuid NOT NULL REFERENCES narrative_sections(id),
  body       text,
  written_by uuid REFERENCES users(id),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (term_id, pupil_id, section_id)
);
```

Narrative is **per term**, not per half term — the card carries one set of
written assessments for the whole term.

Seed the sixteen sections of §1.4 in card order: the seven curriculum areas
under group label "Area of Curriculum", then B through J.

**Who writes each section** (B1, answered; `docs/DECISIONS.md` D15). A
narrative section carries its own **per-class teacher assignment**, set by an
admin. Where no assignment exists, the class teacher writes it — which covers
the behavioural sections B through J and every non-specialist curriculum area.

The two lists of §1.4 are deliberately **not** linked. Mapping the seven
curriculum areas onto the eighteen scored subjects does not work cleanly:
"Computer Skills" → *Computer* and "Physical Education" →
*Physical/Health Education* are fine, but **"Art & Music" has no counterpart**
— the scored list has *Creative Art* and no music subject at all. An explicit
assignment sidesteps the problem and keeps authorship as data the school edits,
per §2.3.

This needs a table for the assignment — class, section, teacher — added in
milestone 3 alongside `narrative_sections`.

```sql
CREATE TABLE comment_bank (
  id         uuid PRIMARY KEY,
  school_id  uuid NOT NULL REFERENCES schools(id),
  scope      text NOT NULL,   -- a narrative_sections.code, or 'class_teacher' | 'head_teacher'
  text       text NOT NULL,
  is_active  boolean NOT NULL DEFAULT true
);
```

A class of 30 needs **480 written passages per term** (16 sections × 30 pupils)
from one class teacher. Without a strong phrase bank this feature will not be
used as intended. Treat the comment bank as core, not optional, and scope its
entries to each section so the suggestions are relevant.

### 4.7 Attendance and growth

```sql
CREATE TABLE attendance_records (
  id            uuid PRIMARY KEY,
  school_id     uuid NOT NULL REFERENCES schools(id),
  term_id       uuid NOT NULL REFERENCES terms(id),
  pupil_id      uuid NOT NULL REFERENCES pupils(id),
  times_present int NOT NULL CHECK (times_present >= 0),
  times_absent  int NOT NULL CHECK (times_absent  >= 0),
  times_late    int NOT NULL DEFAULT 0 CHECK (times_late >= 0),
  recorded_by   uuid REFERENCES users(id),
  UNIQUE (term_id, pupil_id)
);

CREATE TABLE growth_records (
  id              uuid PRIMARY KEY,
  school_id       uuid NOT NULL REFERENCES schools(id),
  term_id         uuid NOT NULL REFERENCES terms(id),
  pupil_id        uuid NOT NULL REFERENCES pupils(id),
  height_start_m  numeric(4,2) CHECK (height_start_m  > 0),
  height_end_m    numeric(4,2) CHECK (height_end_m    > 0),
  weight_start_kg numeric(5,2) CHECK (weight_start_kg > 0),
  weight_end_kg   numeric(5,2) CHECK (weight_end_kg   > 0),
  recorded_by     uuid REFERENCES users(id),
  UNIQUE (term_id, pupil_id)
);
```

`times_present + times_absent` must equal `terms.times_school_opened`, and
`times_present` must not exceed it. Postgres cannot express a cross-table CHECK
— enforce in `services/results.py` **and** with a trigger, so no path can write
a bad row. **⚠ UNCONFIRMED:** whether the school treats present + absent as
exactly equal to times opened, or allows a discrepancy.

### 4.8 Workflow state

Submission is per class; publication is per pupil.

```sql
CREATE TYPE class_term_state AS ENUM
  ('not_started','in_progress','submitted','returned','approved');

CREATE TABLE class_term_status (
  id           uuid PRIMARY KEY,
  school_id    uuid NOT NULL REFERENCES schools(id),
  class_id     uuid NOT NULL REFERENCES classes(id),
  term_id      uuid NOT NULL REFERENCES terms(id),
  state        class_term_state NOT NULL DEFAULT 'not_started',
  submitted_at timestamptz, submitted_by uuid REFERENCES users(id),
  reviewed_at  timestamptz, reviewed_by  uuid REFERENCES users(id),
  return_note  text,
  -- The card signatures frozen at approval (D143, migration 0013).
  class_teacher_signature_id uuid REFERENCES signatures(id),
  head_teacher_signature_id  uuid REFERENCES signatures(id),
  UNIQUE (class_id, term_id)
);

-- A member of staff's signature for the card, uploaded by an admin (D143).
-- A new upload supersedes rather than replaces, so an approved class keeps
-- pointing at the one it was approved with.
CREATE TABLE signatures (
  id            uuid PRIMARY KEY,
  school_id     uuid NOT NULL REFERENCES schools(id),
  user_id       uuid NOT NULL REFERENCES users(id),
  image         bytea NOT NULL,   -- cleaned PNG, transparent paper
  created_at    timestamptz NOT NULL DEFAULT now(),
  created_by    uuid REFERENCES users(id),
  superseded_at timestamptz
);
CREATE UNIQUE INDEX uq_signatures_one_current ON signatures (user_id)
  WHERE superseded_at IS NULL;

CREATE TYPE publication_state AS ENUM ('draft','published','withheld');

CREATE TABLE term_reports (
  id                    uuid PRIMARY KEY,
  school_id             uuid NOT NULL REFERENCES schools(id),
  term_id               uuid NOT NULL REFERENCES terms(id),
  pupil_id              uuid NOT NULL REFERENCES pupils(id),
  class_id              uuid NOT NULL REFERENCES classes(id),
  overall_percentage    numeric(5,2),
  position_text         text,          -- free text; never computed. See §1.4
  no_in_class           int,
  class_teacher_comment text,
  head_teacher_remark   text,
  promotion_decision    text,          -- third term only
  state                 publication_state NOT NULL DEFAULT 'draft',
  published_at          timestamptz, published_by uuid REFERENCES users(id),
  withheld_reason       text,
  parent_acknowledged_at timestamptz,  -- replaces the parent signature
  pdf_object_key        text,
  pdf_generated_at      timestamptz,
  UNIQUE (term_id, pupil_id)
);
```

### 4.9 Audit log

```sql
CREATE TABLE audit_log (
  id          uuid PRIMARY KEY,
  school_id   uuid NOT NULL REFERENCES schools(id),
  actor_id    uuid REFERENCES users(id),
  action      text NOT NULL,
  entity_type text NOT NULL,
  entity_id   uuid,
  before      jsonb,
  after       jsonb,
  reason      text,
  ip_address  inet,
  user_agent  text,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON audit_log (entity_type, entity_id, created_at DESC);
CREATE INDEX ON audit_log (school_id, created_at DESC);
```

Write a row for: every score or narrative change after approval, every publish,
withhold and release, every grading-scale or marks-obtainable change, every
account creation or password reset, and every failed login. A post-publication
edit **requires** a non-empty `reason`; reject the request without one.

---

## 5. Authentication and authorization

### 5.1 Authentication

- Argon2id password hashing (`argon2-cffi`).
- Access token: JWT, 30 minutes, held in memory on the client.
- Refresh token: opaque random string, hashed in the database, 30 days,
  `httpOnly` + `Secure` + `SameSite=Lax` cookie. Rotate on use; detect reuse.
  A token replayed within 30 seconds of its rotation, in a family that is
  still alive, is a race between tabs or a retried request, not reuse (A39).
- Signed in means the refresh token is alive: 30 days **from last use**. The
  clients renew the access token themselves; nobody signs in again because
  half an hour passed (`docs/DECISIONS.md` D116).
- Accounts are **created by the admin**, never self-registered.
- New accounts get a generated temporary password and `must_change_password`.
- Lock for 15 minutes after 5 failed attempts; rate-limit login by IP too.
  The second is `services/ratelimit.py` over the `login_attempts` table: the
  lockout is per account and cannot see one address spraying identifiers,
  where no account ever reaches five failures. A34 fixes the numbers §5.1
  leaves open.

**Parent login identifier.** Accept **either email or phone** against the same
password. Many parents' email addresses are inactive, and an email-only reset
will strand them. Parent password reset is therefore **admin-initiated**: the
admin regenerates a temporary password and passes it on by SMS or WhatsApp.
Self-service email reset is for staff accounts only.

### 5.2 Authorization — enforce at the query layer

Route guards alone are not enough. A subject teacher hitting another class's
results must get a 404, and the filtering must happen where the data is fetched.

Implement `authz/scope.py` exposing one dependency per resource:

```python
async def scoped_class_subjects(user: CurrentUser, session: DbSession) -> Select:
    """Returns a SELECT already filtered to what this user may touch."""
```

Every router builds its query from a scope resolver. No router composes a raw
`select(Model)` against tenant data.

| Action | Admin | Head teacher | Class teacher | Subject teacher | Parent |
|---|---|---|---|---|---|
| Sessions, terms, assessment periods, classes, subjects | ✅ | — | — | — | — |
| Create users, assign teachers | ✅ | — | — | — | — |
| Grading scale, marks obtainable, narrative sections, comment bank | ✅ | — | — | — | — |
| Enter scores | — | — | own class-subjects | own class-subjects | — |
| Write narrative sections — behavioural (B–J) | — | — | own class | — | — |
| Write narrative sections — curriculum (A), non-specialist | — | — | own class | — | — |
| Write narrative sections — curriculum (A), specialist | — | — | — | own class-subjects | — |
| Attendance, growth records | — | — | own class | — | — |
| Submit class for review | — | — | own class | — | — |
| Approve / return class | — | ✅ all | — | — | — |
| Head teacher remark, promotion, position | — | ✅ all | — | — | — |
| Publish / withhold / release | ✅ | — | — | — | — |
| Edit after publication | ✅ (reason required) | — | — | — | — |
| View own children's published reports | — | — | — | — | ✅ |
| Acknowledge a report | — | — | — | — | ✅ |
| View audit log | ✅ | read-only | — | — | — |

Additional invariants:

- A teacher who is class teacher of 4A and subject teacher of French in 5B gets
  the union of both scopes — nothing wider.
- Parents see a `term_report` only when `state = 'published'`. A withheld or
  draft report returns the school-contact message, never a 403 that leaks the
  report's existence.
- Staff cannot read parent endpoints, and parents cannot read any staff endpoint.

---

## 6. Business rules

Every one of these lives in `services/`, never in a router or a component, and
ships with a unit test.

### R1 — Score validation
Each score is ≥ 0 and ≤ the matching column in `marks_obtainable` for that
assessment period (per-class row if present, otherwise the school-wide row).
The error names the applicable maximum. One decimal place.

### R2 — CA test total
Sum of the five CA test columns, null only when all five are null. Computed by
the database as a stored generated column, so no code path can disagree.

### R3 — Period average
First half: *Mid Term Ave.* Second half: *Total Weighted Average*.
**⚠ UNCONFIRMED formula.** Implement as two named functions in
`services/grading.py` with the current best guess clearly marked as a
placeholder, plus a `recompute-averages` management command. Do not scatter the
arithmetic.

*Mid Term Ave.* is **out of 50** (D139, at the school's request): the marks'
share of the marks obtainable, scaled to 50. The card prints 50 as its Marks
Obtainable, and CA Test Total's as the CA tests' maxima added. *Total Weighted
Average* stays a percentage, its weighting still unconfirmed.

### R4 — Grade
Resolved from the active scale before approval, from the snapshotted scale after
it (§4.5). Grade applies to the period average, not to a raw score. **Only the
second half is graded** (D139): the first half's average is out of 50 and the
bands describe 0-100, so a first-half row never carries a letter and the
first-half card has no GRADES column or key.

### R5 — Term and annual averages
On the second-half sheet, *1st Term Ave.*, *2nd Term Ave.* and *Annual Scores
(Ave.)* are per subject, across the terms the pupil was present for. A pupil who
joined in second term averages over two terms, not three. Report the number of
terms counted alongside the figure so a parent can see why it differs.
**⚠ UNCONFIRMED:** whether a term's average is its second-half *Total Weighted
Average*, or a blend of both halves.

### R6 — Grand total and overall percentage
*Grand Total* is the column-wise sum down the subject rows, excluding group
headings. *Overall Percentage* is the pupil's aggregate as a percentage.
**⚠ UNCONFIRMED:** the exact definition of Overall Percentage.

### R7 — Group subjects carry no scores
A subject with `is_group = true` renders as a heading and has no result row.
Reject any attempt to write a score against one.

### R8 — Narrative completeness
A pupil's narrative is complete when every active section has a non-empty body.
Sixteen sections per pupil.

### R9 — Attendance bounds
`times_present + times_absent = terms.times_school_opened`, and
`times_present ≤ times_school_opened`. Service layer plus trigger. The term's
figure may still change afterwards; rows left out of step block R10 until
corrected (docs/DECISIONS.md D133).

### R10 — Class submission gate
A class teacher may submit only when all of these hold:
- every class-subject is complete for both assessment periods of the term
- every pupil's narrative is complete (R8)
- every pupil has a class teacher comment
- every pupil has an attendance record that adds up (R9), and `times_school_opened` is set
- every pupil has a growth record

Return a structured list of what is missing, by subject, by pupil and by
section. "Cannot submit" with no explanation generates support calls every term.

### R11 — Position
Never computed. `position_text` is free text, and since D138 neither printed
nor entered on the review screen. There is no ranking query anywhere in this
codebase.

### R12 — Publication
Publishing acts on a class, with an optional list of pupils to hold back.
Withheld pupils may be released individually later. A parent opening a
non-published report sees exactly:

> Result not yet available. Please contact the school.

### R13 — Post-publication edits
Admin only, reason required, audited. Regenerates the PDF under a new versioned
object key; the previously published PDF is retained, never overwritten.

### R14 — State transitions
Legal transitions only; anything else is 409.

```
not_started → in_progress → submitted → approved
                  ↑             ↓
                  └── returned ─┘
```
Scores and narrative become read-only for teachers on `submitted`. A `returned`
class reopens. After `approved`, only the admin may change anything.

---

## 7. API surface

REST, JSON, under `/api/v1`. FastAPI generates the OpenAPI schema; the frontend
client is generated from it, so never hand-write client types.

```
POST   /auth/login  /auth/refresh  /auth/logout  /auth/change-password

# Admin — setup
GET/POST   /sessions  /terms  /classes  /subjects  /houses
POST       /sessions/{id}/current                     # §2.3: set in the platform
PATCH      /terms/{id}                                # dates, times_school_opened
POST       /terms/{id}/current
GET/POST   /terms/{id}/assessment-periods             # POST upserts on `half`
GET/PUT    /assessment-periods/{id}/marks-obtainable
PATCH      /subjects/{id}                             # §1.5: editable, reorderable
GET/PUT    /classes/{id}/subjects
PUT        /class-subjects/{id}/teacher
PUT        /classes/{id}/class-teacher
GET/PUT    /classes/{id}/narrative-assignments        # B1 / D15
GET/POST   /pupils                                     # manual entry; see DECISIONS N8
PUT        /pupils/{id}/enrollment                    # place, or move class
GET/POST   /users           POST /users/{id}/reset-password
GET/POST   /guardians/{id}/children
GET/POST   /grading-scales  POST /grading-scales/{id}/activate
GET/PUT    /narrative-sections
GET/POST   /comment-bank
GET        /setup-checklist?term_id=

# Teachers — entry
GET    /my/assignments?term_id=
GET    /class-subjects/{id}/entries?assessment_period_id=
PUT    /class-subjects/{id}/entries                   # bulk upsert, main write path
GET    /classes/{id}/narrative?term_id=
PUT    /pupils/{id}/narrative?term_id=
PUT    /classes/{id}/attendance?term_id=
PUT    /classes/{id}/growth?term_id=
PUT    /classes/{id}/comments?term_id=
GET    /classes/{id}/progress?term_id=
POST   /classes/{id}/submit?term_id=                  # 422 + missing-items list

# Head teacher — review
GET    /review/queue?term_id=
GET    /classes/{id}/review?term_id=
PUT    /classes/{id}/remarks?term_id=
POST   /classes/{id}/approve?term_id=
POST   /classes/{id}/return?term_id=                  # { note }

# Admin — publication
POST   /classes/{id}/publish?term_id=                 # { withhold_pupil_ids, reason }
POST   /reports/{id}/release   /reports/{id}/withhold
PATCH  /entries/{id}                                  # { reason } required
GET    /audit?entity_type=&entity_id=

# Parent
GET    /my/children
GET    /my/children/{pupil_id}/reports
GET    /my/children/{pupil_id}/reports/{term_id}
GET    /my/children/{pupil_id}/reports/{term_id}/pdf  # 302 → signed URL, 1 hour TTL (D142)
POST   /my/children/{pupil_id}/reports/{term_id}/acknowledge
```

`PUT /class-subjects/{id}/entries` is the most-used write in the system. It takes
`{ assessment_period_id, rows: [{ pupil_id, ca_test_1..5, mid_term_test | exam }] }`,
validates every row against `marks_obtainable`, and applies all or none. Per-row
errors come back as `{ detail, errors: { <pupil_id>: { <column>: message } } }`
so the grid can highlight the offending cells (`services/errors.py`,
`RowErrors`). A column the sheet does not carry, and a pupil not in the class,
are refused the same way.

Only the columns **present in the request** are written: an omitted column is
left alone and an explicit `null` clears the cell. That is what makes §8.1's
autosave-the-dirty-set possible, and it is why the grid can save one cell.

The response is the whole sheet, not an acknowledgement — `ca_test_total`
(generated by Postgres, R2), `period_average` and the live grade all come back
from the database that produced them rather than being recomputed in the
browser.

`GET /classes/{id}/progress` and `POST /classes/{id}/submit` return the **same
object**, and R10's 422 carries it too, down to the key order. §8.3 disables
the Send button on `ready` and lists `outstanding` beneath it, so the reason
the button is dark and the reason a submission was refused cannot become two
different stories. Three refusals, each a different status: **403** the caller
is not the class teacher, **409** the class has already gone (R14), **422**
something is outstanding, with the list.

`GET /my/assignments` takes **no** `term_id` by default — it resolves the
current term, because §5.2 gives `/terms` to the admin alone and a teacher has
no way to look one up — and returns `{ term, periods, assignments }` rather
than a bare list, for the same reason: without the `assessment_period_id`s
there is no sheet to open (`docs/DECISIONS.md` D51).

The entry endpoints are teacher-only. An admin and a head teacher get a 403
from the capability gate; another teacher's sheet is a 404 from the scope
filter, never a 403, because a 403 confirms it exists. Both halves are
asserted in `tests/integration/test_entry_authz.py`, and
`test_route_coverage.py` fails if any `/api/v1` route outside `/auth` is ever
mounted without a gate or without a row in one of those tables.

`POST /terms` creates the term **and both of its assessment periods**, because
§1.1 states the two halves as a fact about the domain rather than an option
(`docs/DECISIONS.md` D36). The seven verbs marked above that this section
originally omitted are each justified in D37; none of them is new
functionality, they are the missing halves of requirements stated elsewhere in
this document.

`PUT /pupils/{id}/narrative` takes `{ passages: [{ section_id, body }] }` and
applies all or none, with per-section refusals keyed by `section_id`. A section
assigned to another teacher for that class is refused **by name** — D15 splits
authorship, so "something was refused" would leave the teacher guessing which
of sixteen textareas was the problem. An omitted section is left alone and an
explicit `null` clears it, exactly as the score grid's columns behave.

Attendance, growth and the class teacher's comment each gained the **GET** that
§7 omitted, because no screen can edit what it cannot read; `GET` for one
pupil's narrative likewise. `GET /phrases?scope=` is new: §8.2 puts a
phrase-bank button beside every section, and §5.2's comment-bank row is about
*managing* the bank, not reading it (`docs/DECISIONS.md` D55, D57).

`POST /classes/{id}/approve` is the one irreversible step in the workflow. It
freezes `grade_letter` and `grading_scale_id` onto every result row and
`overall_percentage` onto every report (§4.5), in the **same transaction** as
the state change — a class approved with no grades on it could only be fixed by
recomputing, which is the thing §4.5 forbids. It refuses outright if no scale is
active, and returns what it froze so the head teacher can see it rather than
infer it. `GET /review/queue` takes no `term_id` by default, for the reason D51
gives.

Exactly one function in the codebase assigns `grade_letter`, and
`tests/unit/test_grade_snapshot_is_sacred.py` fails the day a second one
appears.

`POST /classes/{id}/publish` takes `{ withhold_pupil_ids, reason }` and refuses
a class that is not `approved` — §1.6 keeps approve and publish as two steps
held by two people, and the head teacher is refused here as firmly as a
teacher is. A `reason` is required only when something is held back; the parent
never sees it. Publishing twice is harmless.

`GET /pupils/{id}/entries?term_id=` is new. §7 lists `PATCH /entries/{id}` and
no admin-reachable route that yields an entry id — the grid is teacher-only
(§5.2) and the review payload is the head teacher's — so without it R13's verb
could not be called at all (`docs/DECISIONS.md` D75).

The parent block's first three endpoints exist from milestone 10, because
"a withheld pupil's parent sees the R12 message" cannot be shown without them.
They return R12's sentence with a **200**, not a 404: "not yet available" is a
normal answer, and a 403 would confirm the report exists. §8.5's screens, the
PDF link and the acknowledgement are milestone 12.

Every endpoint in the admin block is admin-only, declared in the route
signature through `authz/dependencies.py` and asserted cell by cell against
§5.2 in `tests/integration/test_setup_authz.py`; the teacher block is asserted
the same way in `test_teacher_authz.py`. A structural test in
`test_route_coverage.py` fails if any `/api/v1` route outside `/auth` is ever
mounted without a capability gate, or without a row in one of those tables.

---

## 8. Frontend

Next.js App Router. Server components by default; client components only where
there is real interactivity.

### 8.0 The shell, and one route per view

The staff screens sit in one shell — `components/shell/app-shell.tsx`: a
collapsible icon rail from `lg` up, a drawer below it, a header with the
signed-in name and an avatar, and `lucide-react` for every icon. Admin,
teacher and head teacher differ only in their list of links
(`components/shell/nav.ts`) and their role.

**The parent's pages have no sidebar, by decision** — §8.5's budget is the
hard number in this section, and a collapsible sidebar is client state for a
journey three screens long. They share the palette, the cards, the badges and
the header, and navigate by breadcrumbs and a back button (`docs/DECISIONS.md`
D103).

Two rules hold across every screen:

- **A view is a route.** A list never opens its detail beneath itself. Every
  list → detail flow navigates, carries breadcrumbs and a back button, and can
  be linked to and reloaded (D104).
- **Waiting is drawn, not described.** A route segment has a `loading.tsx`, a
  resource still arriving shows a skeleton of the shape that is coming, and a
  button mid-request shows a spinner and keeps its label (D105).
- **A colour never carries meaning alone.** `/admin` and `/review` open on a
  row of stat cards (D113): a status tone is reserved for a real state, always
  ships with an icon and a word, and the numbers themselves wear text tokens.
  Every pair is measured against both themes, not judged by eye — which is how
  the gold token's 3.52:1 was caught (D114).

### 8.1 Score entry grid

Teachers will use this on an Android phone, on patchy data, for 30 pupils across
up to eight numeric columns. If it is slower than their current paper sheet they
will not use the portal.

- Columns follow the active assessment period: five CA tests plus Mid Term Test,
  or five CA tests plus Exam. CA Test Total, period average and grade are
  read-only and update live.
- The **Marks Obtainable** row pins to the top of the grid so the teacher can
  always see each column's maximum.
- Keyboard: `Enter` and `↓` move down the same column, `Tab` moves across.
- Validation inline and immediate — a red cell naming the maximum, not a modal.
- **Autosave** the dirty set every 20 seconds and on blur, with a visible
  "Saved 14:32" / "Saving…" / "Not saved — retrying" indicator.
- **Draft persistence to `localStorage`**, keyed by class-subject and period, so
  a dropped connection loses nothing. Reconcile on reload and say what was
  recovered.
- Below 640px, switch from a table to one card per pupil. Never ship a
  horizontally scrolling eight-column table on a phone.

### 8.2 Narrative writing screen

This is the heaviest task in the system — sixteen passages per pupil, 480 for
a class of 30 — and it belongs to one person, the class teacher.

- Work **pupil by pupil**, not section by section: one pupil, all sixteen
  sections on a page, with previous/next pupil navigation.
- Each section is a plain textarea with a character count and a **phrase bank**
  button scoped to that section.
- Autosave and localStorage drafts, exactly as the grid.
- A progress indicator across the class: "12 of 30 pupils complete".
- Let the teacher copy a section's text from the previous pupil as a starting
  point. They will otherwise do it through the clipboard anyway, and an explicit
  control is honest about it.

If the school confirms all sixteen sections, raise the workload with them
before launch. A reduced set is a product decision, not a technical one.

### 8.3 Class teacher progress view

One page per class: every subject with its state and owner, for both assessment
periods; then the class teacher's own tasks — narrative, attendance, growth,
comments. **Send to head teacher** is disabled until R10 passes, with the
outstanding items listed beneath it.

### 8.4 Head teacher review

Queue of submitted classes. Opening one shows each pupil's card as the parent
will see it, with fields for the remark, the optional position text, and, in
third term, the promotion decision. Approve, or return with a note.

### 8.5 Parent view

The lightest page in the system. Server-rendered, **target under 150 KB** first
load, no client-side fetching for the report itself.

- Login → children as cards → published terms → the report card. Those are
  three routes — `/children`, `/children/[pupilId]`, `/children/[pupilId]/[termId]`
  — not one page that grows (D104). The list makes **one** request; it used to
  make one per child as well.
- A prominent **Download PDF** button and an **Acknowledge** action, which
  replaces the parent signature and the physical return of the card.
- Withheld or unpublished: the R12 message, nothing else.

Assume a 3G connection on a low-end Android device, and test against that.

One client component only: `components/submit-button.tsx`, which puts a
spinner on a server-action form while it is in flight. Everything else here is
server-rendered and works with JavaScript switched off (D106).

---

## 9. Report card PDF

Jinja2 → WeasyPrint → A4 portrait. The photographs in `docs/report-card/` are
the specification; match them before improving anything.

Structure, in order:

1. **Header** — school name, logo, term and half-term title
2. Date · Name of Pupil · Overall Percentage · Class · Year/Session ·
   No. in Class (House and Position were dropped at the school's request,
   D135, D138)
3. **1. Attendance Record** — opened, present, absent, collected late
4. **2. Health and Physical Growth** — height and weight, start and end of term
5. **3. Cognitive Ability** — the score table, Marks Obtainable row at the top,
   English's five sub-rows kept together (the paper's narrow heading column
   was dropped at the school's request, D137), Grand Total at the foot
6. **Key** — the grade bands in force for that report, printed from the
   snapshotted scale, not the current one
7. **Assessment pages** — the sixteen narrative sections, A through J, with
   "Area of Curriculum" grouping its seven
8. **Footer** — class teacher comment, head teacher comment, parent
   acknowledgement, and the card return date

Requirements:

- **Cumulative columns render conditionally.** Under A1 the second-half sheet
  always carries *2nd Term Ave.*, *1st Term Ave.* and *Annual Scores (Ave.)*,
  but they are only meaningful once those terms exist. Render a column only when
  the pupil has results for that term: none in first term, one in second, both
  plus the annual average in third. Never print an empty or zero-filled column.
  This is also what makes A1 cheap to reverse — if the earlier terms turn out to
  print fewer columns, the template already omits them.
- Deterministic output: same data renders byte-identically, so regeneration is
  verifiable.
- Under 300 KB per file.
- Stored at `reports/{session}/{term}/{admission_number}-{version}.pdf`, served
  only through short-lived signed URLs. A guessable public URL would let anyone
  enumerate the school's results.
- Golden-file test: a fixed fixture pupil renders to a PDF whose extracted text
  matches a committed expected output, for both the first-half and second-half
  layouts.

---

## 10. Testing

| Layer | Tool | Coverage |
|---|---|---|
| Unit | pytest | Every rule in §6. Grade boundaries at 39/40/49/50/59/60/69/70/79/80/89/90. CA totals with missing tests. Averages with 1, 2 and 3 terms present. Attendance bounds. |
| Integration | pytest + real Postgres | Every endpoint, every role, including denied cases. |
| Authorization | pytest | Each endpoint × each role, asserting allow or 403/404. The most valuable suite in the project — write it early. |
| Workflow | pytest | Every legal transition, a rejection for each illegal one. |
| PDF | pytest | Golden files for both half-term layouts. |
| E2E | Playwright | Full term: set up → enter both periods → narrative → submit → approve → publish → parent downloads and acknowledges. `web/e2e/full-term.spec.ts`, at a phone viewport, against a freshly seeded database; `docker compose --profile e2e run --rm e2e`. A36 says what is clicked and what is not. `navigation.spec.ts` beside it covers §8.0's shell and every route, and is re-runnable against any seeded stack. |

Do not use SQLite. Generated columns, enums, `citext` and triggers behave
differently; tests would pass against a database you do not run.

Seed data: one school, two classes, 10 pupils each, the full subject tree with
English grouped, 3 teachers, 1 head teacher, 1 admin, 8 parents — one of whom
has two children in different classes, and one pupil who joined in second term.
Those last two fixtures catch most multi-child and cumulative-average bugs.

---

## 11. Deployment and operations

Single host, Docker Compose, Caddy terminating TLS.

Two hostnames under one registrable domain (`docs/DECISIONS.md`, D13):

```
<domain>      → caddy → web (Next.js :3000)
api.<domain>  → caddy → api (FastAPI/uvicorn :8000)
                api   → postgres :5432
                      → R2 (object storage)
```

Both must share a registrable domain, so browser requests from the web app to
the API are cross-origin but still **same-site** — which is what lets the
refresh-token cookie of §5.1 keep `SameSite=Lax`.

- All configuration from environment variables; `.env.example` lists every key.
  No secrets in the repository.
- `/healthz` (liveness) and `/readyz` (database reachable), on the **API host
  only**.
- Structured JSON logs to stdout. Never log scores, narrative text or tokens.
- Sentry with PII scrubbing on.
- **Backups:** nightly `pg_dump` to R2, 30 days retained, plus a dump taken
  immediately before every publish. Results data is irreplaceable — no teacher
  will rewrite 480 passages. Document and test the restore procedure; an
  untested backup is not a backup.
  `app/backup.py` and `python -m app.backup`; the pre-publication dump is in
  `services/publication.py` and **refuses the publish if it fails** (A35).
  `docs/RUNBOOK.md` §2–§3 has the crontab line and the restore procedure,
  rehearsed on 2026-11-05 (`docs/DECISIONS.md` D97, D99). **Still local:** the
  dumps are on the same disk as the database until the R2 account exists.
- Migrations run as an explicit deploy step, never automatically at startup.

---

## 12. Build order

Each milestone ends green — tests passing, migrations applied — before the next
begins. Do not start a milestone's frontend until its API is tested.

| # | Milestone | Done when |
|---|---|---|
| 0 | Settle the **blocking** items in §13 | Recorded in `docs/DECISIONS.md` |
| 1 | Skeleton: Compose, FastAPI, Postgres, Alembic, CI, health checks | `docker compose up` serves `/healthz` |
| 2 | Auth: users, login, refresh, password change, lockout | Auth tests pass for all four roles |
| 3 | Schema: every table in §4, seed data, subject tree | `alembic upgrade head` from empty; constraints proven by tests |
| 4 | Authorization scopes + the §5.2 matrix as tests | Every cell has a passing allow or deny test |
| 5 | Admin setup API + screens, assessment periods, marks obtainable | An admin configures a full term from an empty database |
| 6 | Score entry API + grid (§8.1), both period layouts | A teacher enters a full class on a phone viewport; autosave and recovery verified |
| 7 | Narrative screen (§8.2), attendance, growth, phrase bank | A class teacher completes one pupil's sixteen sections and moves to the next |
| 8 | Submission gate (R10) | Submission blocked with an accurate missing-items list, allowed when complete |
| 9 | Head teacher review, approve, return, grade snapshot | Approval writes `grade_letter` and `grading_scale_id` on every row |
| 10 | Publication, withhold, release, audit log | Withheld pupil's parent sees the R12 message; every action audited |
| 11 | PDF, both layouts, signed URLs | Golden-file tests pass; a guessed key 403s |
| 12 | Parent portal and acknowledgement | Under 150 KB first load; multi-child parent sees both children |
| 13 | Hardening: rate limits, backups, restore drill, E2E | Full-term E2E passes; a restore is performed and documented |

Milestone 0 is short. The four conflicts that genuinely changed the schema were
resolved when this spec was rewritten against the card, and the design absorbs
most of what is still open: the grading scale is versioned data, the column
maxima are configuration, and every formula sits behind a named function. Only
the three items marked **blocking** in §13 must be answered before code. The
rest are needed by the milestone named beside them.

Milestone 4 before 5 is deliberate — retrofitting authorization onto built
endpoints is how school portals leak results.

---

## 13. Open items

Record every answer in `docs/DECISIONS.md` with the date and who decided. Do not
guess and build.

### Blocking — answered 2026-10-20

All three were settled by the client on 2026-10-20. Full wording and
consequences in `docs/DECISIONS.md` (B1–B3). Summary:

| # | Question | Answer |
|---|---|---|
| B1 | Who writes the narrative for specialist subjects? | **Split.** The specialist teacher writes the curriculum-area section for their own subject; the class teacher writes the remaining curriculum areas and all of B–J. §5.2 updated. **Still open:** which of the seven curriculum areas count as specialist, and how "Art & Music" maps to the scored subjects — needed by milestone 3. |
| B2 | Is the head teacher also the admin? | **No — two distinct roles.** The head teacher approves results; a separate admin sees a portal-wide overview. §1.6's approve-then-publish workflow stands unchanged, and `users.role` remains the single-value enum of §4.1. |
| B3 | Which term is go-live, must earlier terms be imported? | **No import of earlier terms.** No historical-import milestone, no CSV format. The cumulative columns of §9 therefore render empty in the first year and are omitted rather than zero-filled, exactly as §9 already requires. **Still open, now low-stakes:** which term is go-live. |

### Needed before the milestone shown

| # | Question | Needed by |
|---|---|---|
| N1 | Which grading scale is current — the card's seven bands, or the six-band scale approved in September? | 9 (grade snapshot) — **reached, and now the most consequential question open.** Approval freezes every grade against whichever scale is active, and §4.5 forbids recomputing afterwards. Approving a term against the wrong scale cannot be put right: the cards are printed. The card's seven bands are seeded and active (A2); confirm before the first approval, not before the first release. |
| N2 | Marks obtainable for CA Test 1–5, Mid Term Test and Exam. Does 40/60 survive as CA Total vs Exam? | 5 (setup) — **reached, not blocking.** The screen and the table are built and nothing defaults; the school's own numbers are simply not in yet, so R1's validation has nothing real to check against. A photograph of a **filled-in** card would settle this, and probably N1 and N3 with it. |
| N3 | The *Total Weighted Average* formula, how 1st/2nd Term Ave. and Annual Scores (Ave.) are derived, **and whether a period average is rounded before a grade band is read from it** — the card's own bands leave 39.5 in no band (`docs/DECISIONS.md` D43). **Reached. Built on a documented placeholder** (A3) and a rounding assumption (A17), both behind one named function each, with `python -m app.recompute_averages` to backfill. Still the single most valuable answer outstanding: it decides what every average on every card says. | 6 |
| N4 | Is *Position (In grades)* filled in, and in what form? | 9 — **reached, not blocking.** `position_text` is free text the head teacher may leave empty (R11), so any answer fits without a change. Nothing computes or displays a rank, and a test asserts that. |
| N5 | Do parents receive the first-half sheet at mid term, or only the full card at term end? | 10 (publication) — **reached in 12, not blocking.** Publication is per **term** (R12), so a parent sees a term's results or nothing; which *sheet* they read is then a view, not a release. The portal shows both, defaulting to the second half — the sheet they hold, with the cumulative columns and the term's comments — and the first half is one link away (`docs/DECISIONS.md` D92). Answering this removes a link or a default, nothing more. |
| N6 | Do health and growth, house, times collected late, and the parent signature carry over to the digital card? | 11 (PDF) — **reached, and answered by printing all four.** The photographs carry them, §9 lists them, and the cost of keeping something the school does not want is one template edit. The parent signature prints as a ruled line, because A8 replaces the physical return with an acknowledgement but the card is also printed and handed over. |
| N7 | All sixteen narrative sections, or a reduced set? | 7 — **reached, not blocking.** All sixteen are built and `is_active` retires any of them without a migration, so a reduced set is a row edit rather than a change. Still worth asking before launch: §8.2 says so, and sixteen passages × thirty pupils is the single largest demand this system makes of one person. |
| N9 | Teacher devices and connectivity — school Wi-Fi, or personal phones on mobile data at home? | 6 (offline behaviour) — **reached, not blocking.** §8.1's own answer is built: autosave every 20s and on blur, `localStorage` drafts reconciled on reload, and a failed save retried rather than lost. The open part is whether to go further — a service worker and a true offline queue — which only matters if teachers work where there is no signal at all. |

`docs/CARD-FINDINGS.md` holds the photographic evidence behind N1–N7.

### Project-level — not code, but they decide whether this lands

- **Hosting account, domain and who pays.** Deployed into HSD's account as a
  service, or the school's own? This decides who holds the backups and what
  happens to the data if the relationship ends.
- **Pilot scope.** Which classes, which term, and whether the school runs paper
  and portal in parallel for one term. Most schools need the parallel run to
  trust the output.
- **Support after handover.** Who a teacher calls at 9pm the night before
  results are released, and who holds the admin account day to day.
- **Data protection.** This system holds minors' records. Nigeria's Data
  Protection Act applies; the school will need a privacy notice and HSD a
  processing agreement with them. Get this checked by someone qualified — it is
  not covered by anything in this document.

- **Login cost on the real host.** A password verification costs **725 ms** in
  the development container (4 cores, Argon2id at RFC 9106's low-memory
  profile), which is about 1.4 logins per second at saturation. §0 puts peak
  at "a few hundred parents on the evening results are released". Measure it on
  the production box before launch; `docs/DECISIONS.md` D61 sets out the
  options, and lowering the cost of a password hash is the school's decision,
  not the code's.

---

## 14. Working assumptions

Each of these is a decision taken to keep building, not a fact the school has
confirmed. They are written here so they can be found and reversed. When one is
confirmed or overturned, move it to `docs/DECISIONS.md` with the date.

| # | Assumption | Cost to reverse |
|---|---|---|
| A1 | First and second term use the same two sheet layouts, with the same columns, as the photographed third-term sheets. | **Low.** The PDF already omits cumulative columns with no data (§9). A narrower earlier-term layout needs only a template variant. |
| A2 | The current grading scale is the card's seven bands (A+ 90–100 … E 0–39), not the six-band scale approved in September. | **Low.** Scales are versioned rows (§4.5). Seed a new scale; published grades are snapshotted and stay correct. |
| A3 | Both period averages — *Mid Term Ave.* and *Total Weighted Average* — are the pupil's marks as a **percentage of the marks obtainable for that sheet**. Blank counts as zero once the row has any score; an untouched row has no average. **Placeholder**, and the two agreeing is part of the placeholder. See `docs/DECISIONS.md` D54. | **Low before launch, high after.** Two functions in `services/grading.py` plus `python -m app.recompute_averages`, which refuses to touch an approved row. Once a term is published, recomputing would rewrite parents' figures, so it does not. |
| A4 | A term's contribution to the annual average is that term's second-half *Total Weighted Average*, not a blend of both halves. | **Low.** One function in `services/cumulative.py`. |
| A5 | `times_present + times_absent` equals `times_school_opened` exactly. | **Low.** Relax the trigger and the service check. |
| A6 | The narrative is written once per term, not per half term. | **Medium.** `narrative_entries` is keyed on `term_id`; moving to half term is a migration plus a rework of §8.2. |
| A7 | Parents log in with email **or** phone, and parent password resets are admin-initiated rather than by email. | **Low.** Both paths exist in the schema. |
| A8 | A digital acknowledgement by the parent replaces the physical signature and the returned card. | **Low** technically. The school may still want paper; that is their call, not a code change. |
| A10 | Deployment is a single host running Docker Compose, with Caddy terminating TLS for one domain. No staging environment is modelled in the repository. | **Low.** A third compose overlay and a second Caddy site block. Taken in milestone 1; see `docs/DECISIONS.md` D8. |
| A12 | A term's dates fall inside its session's, and each half term's window inside its term's. Enforced; see `docs/DECISIONS.md` D39. | **Low.** One guard each in `services/academic.py`. |
| A13 | A sheet's Marks Obtainable row counts as configured once its terminal column (Mid Term Test or Exam) and at least one CA test have a maximum — not all five. | **Low.** One predicate in `services/marks.py`. Tied to N2: a definite answer replaces the judgement. |
| A14 | A column maximum may not be lowered below a score already entered against it; the admin raises it or corrects the entries. | **Low.** One check in `services/marks.py`, and §4.4 still permits the change itself. |
| A15 | Grade bands must cover every **whole** mark from 0 to 100 without overlapping. Fractional coverage is deliberately not claimed, pending N3. | **Low.** One function in `services/grading.py`, with a test that fails on purpose when N3 lands. |
| A16 | The staff screens are client-rendered, because the session cookie is scoped to `api.<domain>` and the web server cannot read it. **Settled for the parent view in milestone 12**, which is server-rendered with its own web-side session (`docs/DECISIONS.md` D89). | **Low.** The two halves are independent: the staff screens keep their in-memory token, the parent's pages never see one. |
| A17 | A period average is **rounded half up to the nearest whole mark** before a grade band is read from it, so 39.5 is a D and 39.49 is an E. | **Low.** One named function, `grading.banded_value`, and `test_period_average.py` pins the current behaviour so answering N3 means changing a test on purpose. |
| A18 | A score may carry **at most one decimal place** (R1's own wording). The column is `numeric(5,2)` because `period_average` shares the type, so this is a service rule rather than a constraint. | **Low.** One check in `services/results.py` and its mirror in `web/lib/scores.ts`. |
| A19 | A teacher may see the school's reference data — calendar, subjects, grading scale, Marks Obtainable, narrative sections — while only an admin may change it. See `docs/DECISIONS.md` D50. | **Low.** One function in `authz/scope.py`, nine call sites. The write surface does not move either way. |
| A20 | A narrative passage is capped at 2000 characters and the class teacher's comment at 1000. | **Low.** One constant in `services/narrative.py` and one in `services/reports.py`. The card's real capacity is a §9 question, so these are a guard against a paste accident rather than a layout decision. |
| A21 | Height is between 0.3 m and 2.5 m and weight between 5 kg and 150 kg. | **Low.** Four bounds in `services/wellbeing.py`. Deliberately wide: they exist to catch centimetres typed into the metres column, not to tell a school what a child may weigh. |
| A22 | The narrative is grouped on screen the way §1.4 groups it on the card — the seven curriculum areas under one heading, then B–J with none — using `narrative_sections.group_label`. | **Low.** It is already data; the screen renders whatever grouping the rows carry. |
| A23 | A class-subject is **complete** for a sheet when every pupil has a score in every column the school has set a maximum for. A pupil who missed a test is marked 0, as on paper. | **Low.** One predicate, `submission.columns_filled`. The weaker reading — "has a period average" — would let a half-entered row through, which is what R10 exists to prevent (R2 coalesces a blank to zero, so such a row still prints a figure). |
| A24 | Submission fills `term_reports.no_in_class` with the roll size, and guarantees a `term_reports` row for every pupil. | **Low.** One loop in `services/submission.py`. §4.8 does not say who sets `no_in_class`; submission is when the roll is final, and publication (R12) and the head teacher's remark both need the rows to exist. |
| A25 | *Overall Percentage* is the mean of the pupil's **second-half** period averages across scored subjects, frozen at approval. **Placeholder** — R6 says the definition is unconfirmed. | **Low before approval, high after.** One function, `grading.overall_percentage`, plus `python -m app.recompute_averages`. Once a class is approved the figure is printed on a card, and §4.5's argument applies to it as much as to a grade. |
| A26 | The head teacher may write the remark, position and promotion while a class is **submitted or approved**, not before submission. | **Low.** One state check in `services/review.py`. R14's lock is on *teachers*; the remark is the head teacher's own and is often typed after approval. |
| A27 | Approving refuses outright if no grading scale is active, rather than approving with blank grades. | **Low.** One check — but the alternative is unrecoverable: §4.5 gives no way to fill a grade in afterwards. |
| A28 | Publishing requires the class to be `approved`; a second publish of the same class is harmless and leaves already-published dates alone. | **Low.** One state check and one branch in `services/publication.py`. The admin will publish, notice something, correct it and publish again — refusing the second run would make a correction mean republishing from scratch. |
| A29 | A withhold needs a reason; a plain publish does not. The reason is never sent to a parent. | **Low.** One check. R12 gives the parent one sentence, so the reason exists for the school's own record and the audit log. |
| A30 | A term's contribution to the annual average is its **second-half** figure where one exists, falling back to the first half. **Placeholder** — R5 says the choice between that and a blend of both halves is unconfirmed. | **Low.** One function, `cumulative.term_average`. The count of terms travels beside every figure, as R5 asks. |
| A31 | Generated cards are cached on the host at `REPORT_STORE`, not in a bucket, and served through signed URLs the API itself issues. | **Low.** `app/pdf/storage.py` is the seam — `put`, `get`, `exists` — and §11's R2 replaces the class and a setting. Nothing above it changes. |
| A32 | The signed download link lives outside `/api/v1`, carries no session, and answers **403** to anything it cannot verify. | **Low.** One route. 403 matches §12's criterion and what an S3-compatible store returns for a bad presigned signature. |
| A33 | "Please return this card to the School on ___" is filled with the term's end date, there being no field for it in the schema. | **Low.** One function, `reportcard._return_date`. If the school means the *next* term's start, that is the one line to change. |
| A34 | §5.1's per-IP login limit is **20 attempts per 15 minutes per address**, counting successes as well as failures, refused with a 429 and `Retry-After`. §5.1 asks for the limit and names no numbers. | **Low.** Two environment keys, `LOGIN_IP_MAX_ATTEMPTS` and `LOGIN_IP_WINDOW_MINUTES`, so a school that shares one connection can be given more room without a deploy. The table behind it is `login_attempts`, holding an address and a moment (migration 0004, `docs/DECISIONS.md` D96). |
| A35 | A publish whose pre-publication dump fails is **refused**, not warned about. §11 requires the dump and does not say what to do when it cannot be taken. | **Low.** One environment key, `REQUIRE_PREPUBLISH_BACKUP`, false to publish past a broken backup store. The alternative default — publish anyway — makes the dump a hope rather than a safety net, and the one time it matters is the time it was missing. |
| A36 | The E2E journey drives **every screen and every transition** in the browser with representative work typed into each, and fills the remaining ~1,600 score cells and ~150 narrative passages through the real API as the real role. §10 names the journey and not how much of it is clicked. | **Low.** More clicking is always possible; it costs runtime, not structure. The all-clicks version is about an hour per run and fails unreadably (`docs/DECISIONS.md` D98). |
| A37 | The **parent's pages carry no sidebar**: the staff shell's collapsible navigation is client state, and §8.5's 150 KB budget is spent on the card. Those pages navigate by breadcrumbs and a back button. §8.5 names the journey and not its chrome. | **Low.** `components/shell/app-shell.tsx` already exists and the parent's layout is one file; adding it is an afternoon, and the measurement in `docs/DECISIONS.md` D103 says what it would cost in bytes. |
| A38 | The school's colours are **navy and gold**, chosen rather than given: the report card is printed black on white and no brand guide was supplied. The logo arrived later (docs/DECISIONS.md D134) and is drawn by the `Crest` component; the colours were not changed to match it. | **Low.** Ten custom properties in `web/app/globals.css` and one `Crest` component. Every screen reads the tokens; none hard-codes a colour. |
| A39 | A refresh token presented again **within 30 seconds of being rotated**, while its family still has a live token, gets a sibling successor instead of revoking the family. §5.1 says "detect reuse" and not what to do when two tabs, a double tap on a slow connection, or a lost response present the same cookie twice — each of which signed the user out completely. Reuse after the window, or of a family ended by logout, a password change or earlier reuse, is still treated as theft. | **Low.** One environment key, `REFRESH_REUSE_GRACE_SECONDS`; 0 restores the strict rule, and `test_a_zero_grace_window_restores_the_strict_rule` holds it to that. The cost of the window is that a thief replaying a stolen token inside those 30 seconds gets a branch of the family; logout and a password change still end it. |
| A11 | The web app and the API stay under **one registrable domain** (`<domain>` and `api.<domain>`), so browser requests between them are cross-origin but same-site. **Confirmed to bite in development:** Chrome treats `localhost` as a public suffix, so `localhost` ↔ `api.localhost` is cross-*site* locally while production is same-site, and `SameSite=Lax` withholds the refresh cookie locally. It errs safe, and `docs/RUNBOOK.md` §4 has the `.test` recipe for an exact mirror (`docs/DECISIONS.md` D100). | **Low** while it holds — CORS origin and cookie attributes are configuration. **Medium** if they ever land on unrelated domains: that forces `SameSite=None; Secure`, removes SameSite's CSRF defence so explicit CSRF tokens are needed, and runs into Safari's ITP. See `docs/DECISIONS.md` D13. |
