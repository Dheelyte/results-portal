"use client";

/**
 * The report card PDF, shown inside the page, with its two main actions —
 * Share and Download — beneath it (D140, D142).
 *
 * A desktop browser shows it in a frame. A phone or tablet doesn't: some
 * show a framed PDF as a blank box, and the rest (Safari on an iPhone
 * among them, though it says it has a viewer) show only the first page.
 * So a touch screen, or a browser with no PDF viewer, gets a button that
 * opens the file in the device's own viewer, which shows every page (D142;
 * the school chose this over adding a PDF-drawing library). Decided after
 * mounting, since only the browser knows.
 *
 * **Share** hands the file itself to the device's share sheet (WhatsApp,
 * email, …), not a link: a parent's link only works while they are signed
 * in, and a staff link is a signed URL that shouldn't travel. The file is
 * fetched as soon as the viewer mounts, because a phone only lets a page
 * share straight from a tap — fetching after the tap would lose it. Where
 * the browser can't share files (most desktops) the button isn't shown.
 */

import { Download, ExternalLink, Share2 } from "lucide-react";
import { useEffect, useState } from "react";

const PRIMARY =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-[var(--brand)] px-5 py-3 text-base font-semibold text-[var(--brand-contrast)] shadow-sm transition hover:bg-[var(--brand-strong)] disabled:opacity-60";
const SECONDARY =
  "inline-flex items-center justify-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-5 py-3 text-base font-semibold shadow-sm transition hover:bg-[var(--surface-raised)] disabled:opacity-60";

export function PdfFrame({
  src,
  downloadHref,
  filename,
  title,
}: {
  /** Where the PDF is shown from (inline). */
  src: string;
  /** Where it is saved from (an attachment). */
  downloadHref: string;
  /** The name the shared file carries. */
  filename: string;
  title: string;
}) {
  const [canFrame, setCanFrame] = useState<boolean | null>(null);
  const [shareable, setShareable] = useState<File | null>(null);
  const [shareFailed, setShareFailed] = useState(false);

  useEffect(() => {
    const touch = window.matchMedia("(pointer: coarse)").matches;
    setCanFrame(!touch && navigator.pdfViewerEnabled !== false);
  }, []);

  useEffect(() => {
    setShareable(null);
    setShareFailed(false);
    const probe = new File([""], "x.pdf", { type: "application/pdf" });
    if (typeof navigator.canShare !== "function" || !navigator.canShare({ files: [probe] })) {
      return;
    }
    const controller = new AbortController();
    fetch(src, { signal: controller.signal })
      .then((response) => (response.ok ? response.blob() : Promise.reject(response.status)))
      .then((blob) => setShareable(new File([blob], filename, { type: "application/pdf" })))
      .catch(() => undefined); // No file, no Share button; Download still works.
    return () => controller.abort();
  }, [src, filename]);

  async function share() {
    if (!shareable) return;
    setShareFailed(false);
    try {
      await navigator.share({ files: [shareable], title: filename.replace(/\.pdf$/, "") });
    } catch (caught) {
      // Closing the share sheet is not a failure.
      if (!(caught instanceof DOMException && caught.name === "AbortError")) {
        setShareFailed(true);
      }
    }
  }

  if (canFrame === null) return null;

  return (
    <div className="flex flex-col gap-4">
      {canFrame ? (
        <iframe
          key={src}
          src={src}
          title={title}
          className="h-[85vh] w-full rounded-xl border border-[var(--border)] bg-white"
        />
      ) : (
        <div className="flex flex-col items-start gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-5">
          <p className="text-base">
            Open the card to see every page in your phone&rsquo;s PDF viewer.
          </p>
          <a href={src} target="_blank" rel="noopener noreferrer" className={SECONDARY}>
            <ExternalLink aria-hidden className="size-5" />
            Open the PDF
          </a>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        {shareable ? (
          <button type="button" onClick={() => void share()} className={PRIMARY}>
            <Share2 aria-hidden className="size-5" />
            Share
          </button>
        ) : null}
        <a href={downloadHref} className={shareable ? SECONDARY : PRIMARY}>
          <Download aria-hidden className="size-5" />
          Download
        </a>
      </div>
      {shareFailed ? (
        <p className="text-sm text-[var(--danger)]">
          The card couldn&rsquo;t be shared. Download it and share the file instead.
        </p>
      ) : null}
    </div>
  );
}
