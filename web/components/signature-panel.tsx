"use client";

/**
 * A member of staff's signature for the report card (D143).
 *
 * An admin uploads a photo or scan; the API turns the paper transparent and
 * crops to the ink, and what comes back is exactly what the card prints.
 * The picture is shrunk here first, so a 12-megapixel phone photo doesn't
 * crawl up a school's connection.
 *
 * The lead class teacher's and the head teacher's signatures print on a
 * class's cards, frozen when the class is approved: a new one here shows on
 * classes approved from now on, never on cards already approved.
 */

import { PenLine, Trash2, Upload } from "lucide-react";
import { useRef } from "react";

import { Button, Notice, Panel, SkeletonTable } from "@/components/ui";
import type { AdminApi } from "@/lib/api/admin";
import { useAction, useResource } from "@/lib/use-async";

/** Longest side sent to the API; plenty for a 12mm line on the card. */
const MAX_SIDE_PX = 1600;

export function SignaturePanel({ api, userId }: { api: AdminApi; userId: string }) {
  const signature = useResource(() => api.signature(userId), [api, userId]);
  const action = useAction(signature.reload);
  const picker = useRef<HTMLInputElement>(null);

  async function upload(file: File) {
    await action.run(
      async () => api.setSignature(userId, await shrink(file)),
      "Signature saved. It prints on cards of classes approved from now on.",
    );
    if (picker.current) picker.current.value = "";
  }

  const current = signature.data;

  return (
    <Panel
      title="Signature on report cards"
      icon={PenLine}
      description="Printed on the cards of a class they lead as class teacher, or as head teacher. A class's cards keep the signature in use when it was approved."
    >
      <div className="flex flex-col gap-4">
        {signature.loading ? (
          <SkeletonTable rows={1} columns={1} label="Loading the signature…" />
        ) : current ? (
          <figure className="flex flex-col gap-2">
            <div className="flex h-28 items-center justify-center rounded-lg border border-[var(--border)] bg-white px-4">
              {/* A data: URL from the API; next/image has nothing to optimise. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={current.image} alt="The signature" className="max-h-20 max-w-full" />
            </div>
            <figcaption className="text-sm text-[var(--muted)]">
              Uploaded {new Date(current.uploaded_at).toLocaleDateString("en-GB")}
            </figcaption>
          </figure>
        ) : (
          <p className="text-sm text-[var(--muted)]">
            No signature yet: their line on the card prints blank. Photograph or scan a signature
            in dark ink on plain white paper.
          </p>
        )}

        <input
          ref={picker}
          type="file"
          accept="image/*"
          className="hidden"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) void upload(file);
          }}
        />
        <div className="flex flex-wrap gap-2">
          <Button
            icon={Upload}
            loading={action.busy}
            onClick={() => picker.current?.click()}
          >
            {current ? "Replace signature" : "Upload signature"}
          </Button>
          {current ? (
            <Button
              variant="ghost-danger"
              icon={Trash2}
              disabled={action.busy}
              onClick={() =>
                void action.run(
                  () => api.removeSignature(userId),
                  "Signature removed. Cards already approved keep it.",
                )
              }
            >
              Remove
            </Button>
          ) : null}
        </div>

        <Notice>{signature.error ?? action.error}</Notice>
        <Notice tone="success">{action.success}</Notice>
      </div>
    </Panel>
  );
}

/** The picture as a JPEG data: URL, no longer than MAX_SIDE_PX on its longest side. */
async function shrink(file: File): Promise<string> {
  const url = URL.createObjectURL(file);
  try {
    const picture = new Image();
    picture.src = url;
    await picture.decode().catch(() => {
      throw new Error("That file isn't a picture this browser can read. Use a JPEG or PNG.");
    });
    const scale = Math.min(1, MAX_SIDE_PX / Math.max(picture.naturalWidth, picture.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(picture.naturalWidth * scale);
    canvas.height = Math.round(picture.naturalHeight * scale);
    const context = canvas.getContext("2d")!;
    // White under a transparent PNG, so its background reads as paper.
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(picture, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.9);
  } finally {
    URL.revokeObjectURL(url);
  }
}
