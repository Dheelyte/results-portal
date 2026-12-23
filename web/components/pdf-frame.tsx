"use client";

/**
 * The report card PDF, shown inside the page (D140).
 *
 * A browser with a built-in PDF viewer (desktop browsers, most tablets)
 * shows it in a frame. One without — most phones, where a framed PDF is a
 * blank box — gets a button that opens it in the phone's own viewer
 * instead. Decided after mounting, since only the browser knows.
 */

import { ExternalLink } from "lucide-react";
import { useEffect, useState } from "react";

export function PdfFrame({ src, title }: { src: string; title: string }) {
  const [canFrame, setCanFrame] = useState<boolean | null>(null);

  useEffect(() => {
    setCanFrame(navigator.pdfViewerEnabled !== false);
  }, []);

  if (canFrame === null) return null;

  if (!canFrame) {
    return (
      <div className="flex flex-col items-start gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-5">
        <p className="text-base">
          This phone can&rsquo;t show the PDF inside the page. Open it to read it in your
          phone&rsquo;s PDF viewer.
        </p>
        <a
          href={src}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-2 rounded-lg bg-[var(--brand)] px-4 py-2.5 text-base font-medium text-[var(--brand-contrast)] shadow-sm"
        >
          <ExternalLink aria-hidden className="size-5" />
          Open the PDF
        </a>
      </div>
    );
  }

  return (
    <iframe
      src={src}
      title={title}
      className="h-[85vh] w-full rounded-xl border border-[var(--border)] bg-white"
    />
  );
}
