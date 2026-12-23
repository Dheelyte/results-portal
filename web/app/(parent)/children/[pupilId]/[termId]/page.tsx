/**
 * One child's report card (ARCHITECTURE.md §8.5, §9, R12).
 *
 * The page §8.5 is strictest about: server-rendered, no client-side fetching
 * for the report itself, under 150 KB of first load, on a 3G connection and
 * a low-end Android device.
 *
 * So this is a server component that fetches once, over the Docker network,
 * and sends HTML. The two actions — download and acknowledge — are a link
 * and a form; neither needs JavaScript. The card's structure is §9's, in the
 * order the paper prints it, because a parent comparing the screen with the
 * card in their hand should find them the same document.
 */

import { Download, Eye, FileText } from "lucide-react";
import Link from "next/link";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { SubmitButton } from "@/components/submit-button";
import { Badge, Card, PageHeader } from "@/components/ui";
import { HALVES, halfFrom, halfLabel } from "@/lib/half";
import {
  apiGet,
  apiPost,
  currentSession,
  refreshSession,
  sessionState,
} from "@/lib/server/session";

interface Line {
  subject_name: string;
  group_name?: string | null;
  group_size: number;
  in_group: boolean;
  values: Record<string, string | null>;
  cumulative: Record<string, string | null>;
  grade?: string | null;
}

interface Card {
  title: string;
  subtitle: string;
  school_name: string;
  date?: string | null;
  pupil_name: string;
  admission_number: string | null;
  overall_percentage?: string | null;
  position_text?: string | null;
  class_name: string;
  session_name: string;
  no_in_class?: number | null;
  house_name?: string | null;
  times_school_opened?: number | null;
  times_present?: number | null;
  times_absent?: number | null;
  times_late?: number | null;
  height_start_m?: string | null;
  height_end_m?: string | null;
  weight_start_kg?: string | null;
  weight_end_kg?: string | null;
  columns: [string, string][];
  cumulative_columns: string[];
  // False on a first-half card: no Grade column (D139).
  graded?: boolean;
  maxima: Record<string, string | null>;
  lines: Line[];
  grand_total: Record<string, string | null>;
  key: [string, string, string][];
  narrative_groups: [string, string | null, [string, string, string | null][]][];
  class_teacher_comment?: string | null;
  head_teacher_remark?: string | null;
  promotion_decision?: string | null;
  return_date?: string | null;
}

/** The early-years progress report (D128), as the PDF prints it. */
interface ProgressReport {
  title: string;
  subtitle: string;
  school_name: string;
  pupil_name: string;
  class_name: string;
  birth_date?: string | null;
  years_in_school?: string | null;
  teachers: string;
  date?: string | null;
  dominance?: string | null;
  sections: {
    heading?: string | null;
    blocks: {
      heading?: string | null;
      items: { marker: string; label: string; body?: string | null }[];
    }[];
  }[];
}

interface Report {
  term_label: string;
  available: boolean;
  acknowledged_at?: string | null;
  message?: string | null;
  card?: Card | null;
  progress_report?: ProgressReport | null;
}

/** A figure as the card prints it: 40, not 40.00; nothing for nothing. */
function show(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const asNumber = Number(value);
  return Number.isFinite(asNumber) ? String(asNumber) : String(value);
}

export default async function ReportPage({
  params,
  searchParams,
}: {
  params: Promise<{ pupilId: string; termId: string }>;
  searchParams: Promise<{ half?: string | string[] }>;
}) {
  const { pupilId, termId } = await params;
  const half = halfFrom((await searchParams).half);
  const state = await sessionState();
  const here = `/children/${pupilId}/${termId}?half=${half}`;
  if (state.kind === "stale") redirect(`/api/session?next=${encodeURIComponent(here)}`);
  if (state.kind === "signed-out") redirect("/");
  const session = state.session;

  const report = await apiGet<Report>(
    session,
    `/my/children/${pupilId}/reports/${termId}?half=${half}`,
  );

  if (!report) {
    // Not this parent's child, or no such term. R12's wording either way:
    // nothing here confirms whether a report exists.
    return (
      <Unavailable
        pupilId={pupilId}
        message="Result not yet available. Please contact the school."
      />
    );
  }

  if (!report.available || !(report.card || report.progress_report)) {
    return <Unavailable pupilId={pupilId} message={report.message ?? ""} />;
  }

  async function acknowledge() {
    "use server";
    // A server action may write cookies, so it can renew the session itself
    // rather than throwing away the tap (D89).
    const live = (await currentSession()) ?? (await refreshSession());
    if (!live) redirect("/");
    await apiPost(live, `/my/children/${pupilId}/reports/${termId}/acknowledge`);
    const { revalidatePath } = await import("next/cache");
    revalidatePath(`/children/${pupilId}/${termId}`);
  }

  if (report.progress_report) {
    return (
      <ProgressReportView
        pupilId={pupilId}
        termId={termId}
        termLabel={report.term_label}
        acknowledgedAt={report.acknowledged_at ?? null}
        acknowledge={acknowledge}
        report={report.progress_report}
      />
    );
  }

  const card = report.card!;
  const graded = card.graded !== false;

  return (
    <>
      <PageHeader
        breadcrumbs={[
          { label: "Your children", href: "/children" },
          { label: card.pupil_name, href: `/children/${pupilId}` },
          { label: report.term_label },
        ]}
        back={{ href: `/children/${pupilId}`, label: card.pupil_name }}
        title={report.term_label}
        description={`${card.pupil_name} · ${card.class_name}`}
        badge={
          report.acknowledged_at ? (
            <Badge tone="good" icon={Eye}>
              Seen
            </Badge>
          ) : null
        }
        actions={
          <nav
            aria-label="Which half of the term"
            className="flex overflow-hidden rounded-lg border border-[var(--border)] text-xs"
          >
            {HALVES.map((option) => (
              <Link
                key={option}
                href={`/children/${pupilId}/${termId}?half=${option}`}
                aria-current={option === half ? "page" : undefined}
                className={
                  option === half
                    ? "bg-[var(--brand)] px-3 py-2 font-medium text-[var(--brand-contrast)]"
                    : "px-3 py-2 text-[var(--muted)] hover:bg-[var(--surface-raised)]"
                }
              >
                {halfLabel(option)}
              </Link>
            ))}
          </nav>
        }
      />

      {/* The card's look (D138): the app's own colours, so it reads in the
          dark theme too, and type a size up from the rest of the portal —
          most parents read this on a phone, and many of them are older. */}
      <Card className="overflow-hidden">
        <header className="border-b-4 border-[var(--gold)] bg-[var(--brand)] px-4 py-5 text-center text-[var(--brand-contrast)]">
          <p className="text-base font-medium opacity-90">{card.school_name}</p>
          <h1 className="mt-1 text-lg font-bold leading-snug">{card.title}</h1>
          <p className="mt-2 inline-block rounded-full bg-[var(--gold-soft)] px-3 py-0.5 text-sm font-semibold tracking-wide text-[var(--gold)]">
            {card.subtitle}
          </p>
        </header>

        <dl className="grid grid-cols-1 gap-x-8 gap-y-3 px-4 py-4 sm:grid-cols-2">
          <Entry label="Name of Pupil" value={card.pupil_name} />
          <Entry label="Date" value={card.date} />
          <Entry label="Class" value={card.class_name} />
          <Entry label="Year/Session" value={card.session_name} />
          <Entry label="No. in Class" value={card.no_in_class} />
          <Entry label="Overall Percentage" value={show(card.overall_percentage)} />
        </dl>
      </Card>

      <div className="grid gap-4 sm:grid-cols-2">
        <Card className="px-4 py-4">
          <SectionTitle>1. Attendance Record</SectionTitle>
          <dl className="grid grid-cols-2 gap-3">
            <Figure label="Times School Opened" value={card.times_school_opened} />
            <Figure label="Times Present" value={card.times_present} />
            <Figure label="Times Absent" value={card.times_absent} />
            <Figure label="Times Collected Late" value={card.times_late} />
          </dl>
        </Card>

        <Card className="px-4 py-4">
          <SectionTitle>2. Health and Physical Growth</SectionTitle>
          <dl className="grid grid-cols-2 gap-3">
            <Figure label="Height, start of term" value={suffix(card.height_start_m, "m")} />
            <Figure label="Height, end of term" value={suffix(card.height_end_m, "m")} />
            <Figure label="Weight, start of term" value={suffix(card.weight_start_kg, "kg")} />
            <Figure label="Weight, end of term" value={suffix(card.weight_end_kg, "kg")} />
          </dl>
        </Card>
      </div>

      <Card className="px-0 py-4">
        <div className="px-4">
          <SectionTitle>3. Cognitive Ability</SectionTitle>
          <p className="mb-2 text-sm text-[var(--muted)] sm:hidden">
            Swipe the table sideways to see every column.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-base">
            <thead>
              <tr className="bg-[var(--brand)] text-[var(--brand-contrast)]">
                {/* The subject column stays put while the figures scroll, so
                    a parent on a phone always knows which row they are on. */}
                <th className="sticky left-0 z-10 bg-[var(--brand)] px-3 py-2 text-left text-sm font-semibold">
                  Subject
                </th>
                {card.columns.map(([key, label]) => (
                  <th key={key} className="px-2 py-2 text-center text-xs font-semibold uppercase leading-tight">
                    {label}
                  </th>
                ))}
                {card.cumulative_columns.map((label) => (
                  <th key={label} className="px-2 py-2 text-center text-xs font-semibold uppercase leading-tight">
                    {label}
                  </th>
                ))}
                {graded ? (
                  <th className="px-3 py-2 text-center text-sm font-semibold">Grade</th>
                ) : null}
              </tr>
            </thead>
            <tbody>
              <tr className="bg-[var(--surface-raised)] text-[var(--muted)]">
                <th className="sticky left-0 z-10 whitespace-nowrap bg-[var(--surface-raised)] px-3 py-2 text-left text-sm font-semibold">
                  Marks Obtainable
                </th>
                {card.columns.map(([key]) => (
                  <td key={key} className="px-2 py-2 text-center font-semibold tabular-nums">
                    {show(card.maxima[key])}
                  </td>
                ))}
                {card.cumulative_columns.map((label) => (
                  <td key={label} />
                ))}
                {graded ? <td /> : null}
              </tr>

              {card.lines.map((line) => (
                <tr key={line.subject_name} className="border-b border-[var(--border)]">
                  <th className="sticky left-0 z-10 whitespace-nowrap bg-[var(--surface)] px-3 py-2.5 text-left font-medium">
                    {/* §9: English spans its sub-rows. On a phone a spanning
                        cell is unreadable, so the heading prefixes the row. */}
                    {line.in_group && line.group_name ? (
                      <span className="block text-xs font-semibold uppercase tracking-wide text-[var(--muted)]">
                        {line.group_name}
                      </span>
                    ) : null}
                    {line.subject_name}
                  </th>
                  {card.columns.map(([key]) => (
                    <td key={key} className="px-2 py-2.5 text-center tabular-nums">
                      {show(line.values[key])}
                    </td>
                  ))}
                  {card.cumulative_columns.map((label) => (
                    <td key={label} className="px-2 py-2.5 text-center tabular-nums">
                      {show(line.cumulative[label])}
                    </td>
                  ))}
                  {graded ? (
                    <td className="px-3 py-2.5 text-center">
                      {line.grade ? (
                        <span className="inline-block min-w-9 rounded-md bg-[var(--gold-soft)] px-2 py-0.5 font-bold text-[var(--gold)]">
                          {line.grade}
                        </span>
                      ) : null}
                    </td>
                  ) : null}
                </tr>
              ))}

              <tr className="border-t-2 border-[var(--brand)] bg-[var(--brand-soft)] font-bold">
                <th className="sticky left-0 z-10 whitespace-nowrap bg-[var(--brand-soft)] px-3 py-2.5 text-left">
                  Grand Total
                </th>
                {card.columns.map(([key]) => (
                  <td key={key} className="px-2 py-2.5 text-center tabular-nums">
                    {show(card.grand_total[key])}
                  </td>
                ))}
                {card.cumulative_columns.map((label) => (
                  <td key={label} className="px-2 py-2.5 text-center tabular-nums">
                    {show(card.grand_total[label])}
                  </td>
                ))}
                {graded ? <td /> : null}
              </tr>
            </tbody>
          </table>
        </div>

        {card.key.length > 0 ? (
          <div className="px-4 pt-4">
            <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-[var(--muted)]">
              Key
            </h3>
            <ul className="flex flex-wrap gap-2">
              {card.key.map(([letter, remark, range]) => (
                <li
                  key={letter}
                  className="rounded-lg border border-[var(--border)] bg-[var(--surface-raised)] px-2.5 py-1 text-sm"
                >
                  <span className="font-bold text-[var(--gold)]">{letter}</span> = {remark} {range}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </Card>

      <Card className="px-4 py-4">
        <SectionTitle>Assessment</SectionTitle>
        {card.narrative_groups.map(([letter, groupLabel, sections]) => (
          <div key={`${letter}-${groupLabel ?? ""}`}>
            {groupLabel ? (
              <p className="mt-3 text-base font-semibold text-[var(--muted)]">
                {letter}) {groupLabel}
              </p>
            ) : null}
            <dl className={groupLabel ? "ml-4" : ""}>
              {sections.map(([code, label, body]) => (
                <div key={code} className="mt-3 border-b border-[var(--border)] pb-3 last:border-b-0">
                  <dt className="text-base font-semibold text-[var(--brand)]">{label}</dt>
                  <dd className="mt-1 text-base leading-relaxed">{body ?? "—"}</dd>
                </div>
              ))}
            </dl>
          </div>
        ))}
      </Card>

      {card.class_teacher_comment || card.head_teacher_remark || card.promotion_decision ? (
        <Card className="flex flex-col gap-4 border-l-4 border-l-[var(--gold)] px-4 py-4">
          {card.class_teacher_comment ? (
            <Remark label="Class Teacher's Comment" text={card.class_teacher_comment} />
          ) : null}
          {card.head_teacher_remark ? (
            <Remark label="Head Teacher's Comment" text={card.head_teacher_remark} />
          ) : null}
          {card.promotion_decision ? (
            <Remark label="Promotion" text={card.promotion_decision} />
          ) : null}
        </Card>
      ) : null}

      <Card className="flex flex-wrap items-center gap-3 px-4 py-4">
        {/* Plain links, not JavaScript that fetches a blob (§9, D140). "View"
            shows the PDF on the site; "Download" saves it. Both go through
            `/api/reports/…`, which reads the session cookie. `<a>` rather
            than `ButtonLink`, because `next/link` would prefetch the file. */}
        <a
          href={`/children/${pupilId}/${termId}/pdf?half=${half}`}
          className="inline-flex items-center justify-center gap-2 rounded-lg bg-[var(--brand)] px-4 py-2.5 text-base font-medium text-[var(--brand-contrast)] shadow-sm transition hover:bg-[var(--brand-strong)]"
        >
          <FileText aria-hidden className="size-5" />
          View PDF
        </a>
        <a
          href={`/api/reports/${pupilId}/${termId}?half=${half}&download=1`}
          className="inline-flex items-center justify-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-2.5 text-base font-medium shadow-sm transition hover:bg-[var(--surface-raised)]"
        >
          <Download aria-hidden className="size-5" />
          Download PDF
        </a>

        {report.acknowledged_at ? (
          <span className="flex items-center gap-1.5 text-sm text-[var(--success)]">
            <Eye aria-hidden className="size-4" />
            You confirmed you have seen this result.
          </span>
        ) : (
          <form action={acknowledge}>
            <SubmitButton
              variant="secondary"
              icon={<Eye aria-hidden className="size-4 shrink-0" />}
            >
              I have seen this result
            </SubmitButton>
          </form>
        )}
      </Card>
    </>
  );
}

/**
 * An early-years child's term (D128): the Nursery Progress Report Form, in
 * the PDF's order. One per term, so there is no half-term switch.
 */
function ProgressReportView({
  pupilId,
  termId,
  termLabel,
  acknowledgedAt,
  acknowledge,
  report,
}: {
  pupilId: string;
  termId: string;
  termLabel: string;
  acknowledgedAt: string | null;
  acknowledge: () => Promise<void>;
  report: ProgressReport;
}) {
  return (
    <>
      <PageHeader
        breadcrumbs={[
          { label: "Your children", href: "/children" },
          { label: report.pupil_name, href: `/children/${pupilId}` },
          { label: termLabel },
        ]}
        back={{ href: `/children/${pupilId}`, label: report.pupil_name }}
        title={termLabel}
        description={`${report.pupil_name} · ${report.class_name}`}
        badge={
          acknowledgedAt ? (
            <Badge tone="good" icon={Eye}>
              Seen
            </Badge>
          ) : null
        }
      />

      <header className="text-center">
        <p className="text-sm">{report.school_name}</p>
        <h1 className="text-base font-bold">{report.title}</h1>
        <p className="text-sm font-semibold">{report.subtitle}</p>
      </header>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm">
        <Entry label="Child's Name" value={report.pupil_name} />
        <Entry label="Class" value={report.class_name} />
        <Entry label="Birth Date" value={report.birth_date} />
        <Entry label="Years in School" value={report.years_in_school} />
        <Entry label="Teacher(s)" value={report.teachers} />
        <Entry label="Date of This Report" value={report.date} />
        <Entry label="Dominance" value={report.dominance} />
      </dl>

      {report.sections.map((section, index) => (
        <section key={`${section.heading ?? ""}-${index}`}>
          {section.heading ? (
            <h2 className="border-b border-[var(--border)] pb-1 text-sm font-bold uppercase">
              {section.heading}
            </h2>
          ) : null}
          {section.blocks.map((block, blockIndex) => (
            <div key={`${block.heading ?? ""}-${blockIndex}`} className="mt-2">
              {block.heading ? <p className="text-sm font-semibold">{block.heading}</p> : null}
              <dl className={block.heading ? "ml-4" : ""}>
                {block.items.map((item, itemIndex) => (
                  <div key={`${item.label}-${itemIndex}`} className="mt-1.5">
                    <dt className="text-sm font-medium">
                      {item.marker ? `${item.marker} ` : ""}
                      {item.label}
                    </dt>
                    <dd className="whitespace-pre-line text-sm text-[var(--muted)]">
                      {item.body ?? "—"}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </section>
      ))}

      <Card className="flex flex-wrap items-center gap-3 px-4 py-4">
        {/* Plain links for the reasons the primary card's are (§9, D140). */}
        <a
          href={`/children/${pupilId}/${termId}/pdf`}
          className="inline-flex items-center justify-center gap-2 rounded-lg bg-[var(--brand)] px-4 py-2.5 text-base font-medium text-[var(--brand-contrast)] shadow-sm transition hover:bg-[var(--brand-strong)]"
        >
          <FileText aria-hidden className="size-5" />
          View PDF
        </a>
        <a
          href={`/api/reports/${pupilId}/${termId}?download=1`}
          className="inline-flex items-center justify-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-2.5 text-base font-medium shadow-sm transition hover:bg-[var(--surface-raised)]"
        >
          <Download aria-hidden className="size-5" />
          Download PDF
        </a>

        {acknowledgedAt ? (
          <span className="flex items-center gap-1.5 text-sm text-[var(--success)]">
            <Eye aria-hidden className="size-4" />
            You confirmed you have seen this result.
          </span>
        ) : (
          <form action={acknowledge}>
            <SubmitButton
              variant="secondary"
              icon={<Eye aria-hidden className="size-4 shrink-0" />}
            >
              I have seen this result
            </SubmitButton>
          </form>
        )}
      </Card>
    </>
  );
}

function Entry({
  label,
  value,
}: {
  label: string;
  value: string | number | null | undefined;
}) {
  return (
    <div>
      <dt className="text-sm text-[var(--muted)]">{label}</dt>
      <dd className="border-b border-[var(--border)] pb-1 text-base font-semibold">
        {value ?? ""}
      </dd>
    </div>
  );
}

/** A section's heading on the card, with a gold rule as the PDF has a pink one. */
function SectionTitle({ children }: { children: ReactNode }) {
  return (
    <h2 className="mb-3 border-l-4 border-[var(--gold)] pl-2.5 text-base font-bold uppercase tracking-wide text-[var(--brand)]">
      {children}
    </h2>
  );
}

/** One attendance or growth figure: the number large, its label beneath. */
function Figure({ label, value }: { label: string; value: string | number | null | undefined }) {
  return (
    // Reversed so the number shows first while <dt> still precedes <dd>.
    <div className="flex flex-col-reverse rounded-lg bg-[var(--surface-raised)] px-3 py-2.5">
      <dt className="text-sm text-[var(--muted)]">{label}</dt>
      <dd className="text-xl font-bold tabular-nums">{value ?? "—"}</dd>
    </div>
  );
}

function Remark({ label, text }: { label: string; text: string }) {
  return (
    <div>
      <h3 className="text-base font-semibold text-[var(--brand)]">{label}</h3>
      <p className="mt-1 text-base leading-relaxed">{text}</p>
    </div>
  );
}

function suffix(value: string | null | undefined, unit: string): string {
  return value ? `${show(value)} ${unit}` : "";
}

/** R12's sentence, and nothing else. */
function Unavailable({ message, pupilId }: { message: string; pupilId: string }) {
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: "Your children", href: "/children" }, { label: "Result" }]}
        back={{ href: `/children/${pupilId}`, label: "Back" }}
        title="Result"
      />
      <Card className="px-4 py-4">
        <p className="text-sm">{message}</p>
      </Card>
    </>
  );
}
