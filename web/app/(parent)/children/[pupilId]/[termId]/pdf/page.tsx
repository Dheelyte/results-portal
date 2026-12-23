/**
 * The report card PDF, viewed on the site before it is saved (D140).
 *
 * The frame and the download both go through `/api/reports/…`, which reads
 * the session cookie and streams the file; `?download=1` makes it a save
 * rather than a view. Nothing here fetches the PDF in JavaScript, so there
 * is never a `blob:` address, only a real one.
 */

import { redirect } from "next/navigation";

import { PdfFrame } from "@/components/pdf-frame";
import { PageHeader } from "@/components/ui";
import { halfFrom, halfLabel } from "@/lib/half";
import { apiGet, sessionState } from "@/lib/server/session";

interface Report {
  term_label: string;
  available: boolean;
  card?: { pupil_name: string } | null;
  // An early-years child's report (D128): one per term, no halves.
  progress_report?: { pupil_name: string } | null;
}

export default async function ReportPdfPage({
  params,
  searchParams,
}: {
  params: Promise<{ pupilId: string; termId: string }>;
  searchParams: Promise<{ half?: string | string[] }>;
}) {
  const { pupilId, termId } = await params;
  const half = halfFrom((await searchParams).half);
  const cardPage = `/children/${pupilId}/${termId}?half=${half}`;
  const here = `/children/${pupilId}/${termId}/pdf?half=${half}`;

  const state = await sessionState();
  if (state.kind === "stale") redirect(`/api/session?next=${encodeURIComponent(here)}`);
  if (state.kind === "signed-out") redirect("/");

  const report = await apiGet<Report>(
    state.session,
    `/my/children/${pupilId}/reports/${termId}?half=${half}`,
  );
  const pupilName = report?.card?.pupil_name ?? report?.progress_report?.pupil_name;
  // Nothing to show: back to the card page, which says why in R12's words.
  if (!report?.available || !pupilName) redirect(cardPage);
  const early = !report.card;

  const file = `/api/reports/${pupilId}/${termId}?half=${half}`;

  return (
    <>
      <PageHeader
        breadcrumbs={[
          { label: "Your children", href: "/children" },
          { label: pupilName, href: `/children/${pupilId}` },
          { label: report.term_label, href: cardPage },
          { label: "PDF" },
        ]}
        back={{ href: cardPage, label: "Back to the result" }}
        title={early ? report.term_label : `${report.term_label} · ${halfLabel(half)}`}
        description={pupilName}
      />

      {/* Share and Download sit under the PDF: the page's two main actions (D142). */}
      <PdfFrame
        src={file}
        downloadHref={`${file}&download=1`}
        filename={fileName(
          [pupilName, report.term_label, early ? null : halfLabel(half)],
        )}
        title={`${pupilName}'s report`}
      />
    </>
  );
}

/** "Okafor Ada — First Term 2026-2027 — First half.pdf": what the shared or
 *  saved file is called. Characters a file system refuses become "-". */
function fileName(parts: (string | null)[]): string {
  const name = parts.filter(Boolean).join(" — ");
  return `${name.replace(/[\\/:*?"<>|]+/g, "-")}.pdf`;
}
