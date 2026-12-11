"use client";

/**
 * One subject's written passage for every pupil in a class (D130).
 *
 * The class teacher writes pupil by pupil through every section. A subject
 * teacher writes one section — their subject — for the whole class, so this
 * page is the other way round: one box per pupil. Autosave and the
 * localStorage draft are the same two modules the narrative form and the
 * score grid use.
 */

import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { PhraseBank } from "@/components/narrative-form";
import { Badge, Button, EmptyState, Notice, PageHeader, SkeletonPanel } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import type { SubjectNarrative, SubjectPassageSave, TeacherApi } from "@/lib/api/teacher";
import { useTeacherApi } from "@/lib/api/use-teacher";
import { clearDraft, readDraft, unreconciled, writeDraft, type Draft } from "@/lib/drafts";
import { TERM_LABELS, pupilName } from "@/lib/format";
import { countCells, isEmpty, merge, type Cells } from "@/lib/scores";
import { autosaveLabel, useAutosave } from "@/lib/use-autosave";
import { useResource } from "@/lib/use-async";

/** The one column of each pupil's row in the draft store. */
const BODY = "body";

export default function SubjectNarrativePage() {
  const api = useTeacherApi();
  const { classSubjectId } = useParams<{ classSubjectId: string }>();

  const workload = useResource((signal) => api!.workload(undefined, signal), [api], {
    enabled: Boolean(api),
  });
  const termId = workload.data?.term.id ?? null;

  const page = useResource(
    (signal) => api!.subjectNarrative(classSubjectId, termId!, signal),
    [api, classSubjectId, termId],
    { enabled: Boolean(api) && Boolean(termId) },
  );

  const back = { href: "/teacher", label: "My sheets" };

  if (!api || workload.loading || (termId && page.loading)) {
    return (
      <>
        <PageHeader
          breadcrumbs={[{ label: "My sheets", href: "/teacher" }]}
          back={back}
          title="Written assessment"
        />
        <SkeletonPanel rows={8} label="Loading the class…" />
      </>
    );
  }
  if (workload.error) return <Notice>{workload.error}</Notice>;
  if (page.error) return <Notice>{page.error}</Notice>;
  if (!page.data || !termId) return null;

  const term = workload.data?.term;
  const data = page.data;

  return (
    <>
      <PageHeader
        breadcrumbs={[
          { label: "My sheets", href: "/teacher" },
          { label: `${data.class_name} — ${data.label}` },
        ]}
        back={back}
        title={`${data.label}: written assessment`}
        description={`${data.class_name}${
          term ? ` · ${TERM_LABELS[term.number] ?? term.number}, ${term.academic_session_name}` : ""
        } · one passage per pupil, printed on the card under Area of Curriculum`}
      />
      {/* Keyed on the term so a new term never inherits the last one's state. */}
      <SubjectForm key={`${classSubjectId}-${termId}`} page={data} api={api} termId={termId} />
    </>
  );
}

function savedCells(page: SubjectNarrative): Cells {
  const cells: Cells = {};
  for (const row of page.rows ?? []) cells[row.pupil_id] = { [BODY]: row.body ?? "" };
  return cells;
}

function SubjectForm({
  page,
  api,
  termId,
}: {
  page: SubjectNarrative;
  api: TeacherApi;
  termId: string;
}) {
  const [current, setCurrent] = useState(page);
  const saved = useMemo(() => savedCells(current), [current]);
  const [values, setValues] = useState<Cells>(saved);
  const [dirty, setDirty] = useState<Cells>({});
  const [rejections, setRejections] = useState<Record<string, string>>({});
  const [recovered, setRecovered] = useState<Draft | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [openBank, setOpenBank] = useState<string | null>(null);

  const draftScope = `subject-narrative-${current.class_subject_id}`;
  const locked = !current.editable || !current.writable;

  /* --- Draft recovery, the same contract as the narrative form -------- */
  useEffect(() => {
    const draft = readDraft(draftScope, termId);
    if (!draft) return;
    const pending = unreconciled(draft.values, savedCells(page));
    if (isEmpty(pending)) {
      clearDraft(draftScope, termId);
      return;
    }
    setValues((existing) => merge(existing, pending));
    setDirty((existing) => merge(existing, pending));
    setRecovered({ values: pending, at: draft.at });
    // Once, against what the server sent on load.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftScope, termId]);

  useEffect(() => {
    writeDraft(draftScope, termId, dirty);
  }, [draftScope, termId, dirty]);

  const dirtyCount = countCells(dirty);

  const save = useCallback(async () => {
    const rows: SubjectPassageSave[] = Object.entries(dirty).map(([pupilId, row]) => ({
      pupil_id: pupilId,
      body: (row[BODY] ?? "").trim() === "" ? null : (row[BODY] ?? null),
    }));
    if (rows.length === 0) return;

    let fresh: SubjectNarrative;
    try {
      fresh = await api.saveSubjectNarrative(current.class_subject_id, termId, rows);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 422) {
        const flat: Record<string, string> = {};
        for (const [pupilId, fields] of Object.entries(caught.rows ?? {})) {
          flat[pupilId] = Object.values(fields)[0] ?? "This passage was refused.";
        }
        setRejections(flat);
      }
      setFailure(caught instanceof ApiError ? caught.message : "Could not save.");
      throw caught;
    }

    const sent = new Set(rows.map((row) => row.pupil_id));
    setRejections({});
    setFailure(null);
    setCurrent(fresh);
    setDirty((existing) => {
      const next: Cells = {};
      for (const [pupilId, row] of Object.entries(existing)) {
        if (!sent.has(pupilId)) next[pupilId] = row;
      }
      return next;
    });
    clearDraft(draftScope, termId);
  }, [api, current.class_subject_id, dirty, draftScope, termId]);

  const autosave = useAutosave({
    hasPending: dirtyCount > 0,
    save,
    isRetryable: (error) => !(error instanceof ApiError && [403, 409, 422].includes(error.status)),
    enabled: !locked,
  });

  const change = useCallback(
    (pupilId: string, text: string) => {
      setValues((existing) => ({ ...existing, [pupilId]: { [BODY]: text } }));
      setDirty((existing) => {
        const next = { ...existing };
        if (text === (saved[pupilId]?.[BODY] ?? "")) delete next[pupilId];
        else next[pupilId] = { [BODY]: text };
        return next;
      });
      setRejections((existing) => {
        const next = { ...existing };
        delete next[pupilId];
        return next;
      });
    },
    [saved],
  );

  const rows = current.rows ?? [];

  return (
    <div className="flex flex-col gap-5">
      {!current.writable ? (
        <Notice tone="info">
          Only the teacher assigned to {current.label} for {current.class_name} writes this
          passage, so it is read-only here.
        </Notice>
      ) : !current.editable ? (
        <Notice tone="info">
          {current.state === "submitted"
            ? "This class has been submitted for review, so its written assessment is read-only. Ask the class teacher if a correction is needed."
            : "This class has been approved, so its written assessment is final."}
        </Notice>
      ) : null}

      {recovered ? (
        <Notice tone="warning">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>
              Recovered {countCells(recovered.values)} unsaved{" "}
              {countCells(recovered.values) === 1 ? "passage" : "passages"} from this device, last
              changed{" "}
              {new Date(recovered.at).toLocaleString("en-NG", { timeZone: "Africa/Lagos" })}.
            </span>
            <span className="flex gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setValues(saved);
                  setDirty({});
                  clearDraft(draftScope, termId);
                  setRecovered(null);
                }}
              >
                Discard them
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setRecovered(null);
                  autosave.saveNow();
                }}
              >
                Save them now
              </Button>
            </span>
          </div>
        </Notice>
      ) : null}

      {failure ? <Notice tone="error">{failure}</Notice> : null}

      <div className="sticky top-14 z-20 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2">
        <p aria-live="polite" className="text-sm text-[var(--muted)]">
          {autosaveLabel(autosave.state, autosave.savedAt)}
          {dirtyCount > 0 ? ` · ${dirtyCount} unsaved` : ""}
        </p>
        <div className="flex items-center gap-2">
          <Badge tone={current.written === current.roll_size && rows.length ? "good" : "neutral"}>
            {current.written} of {current.roll_size} written
          </Badge>
          <Button
            onClick={autosave.saveNow}
            loading={autosave.state === "saving"}
            disabled={locked || dirtyCount === 0}
          >
            Save now
          </Button>
        </div>
      </div>

      {rows.length === 0 ? (
        <EmptyState
          title="No pupils are enrolled in this class"
          description="Nobody is on this class's roll for the current session, so there is nothing to write."
        />
      ) : null}

      {rows.map((row) => {
        const text = values[row.pupil_id]?.[BODY] ?? "";
        const error = rejections[row.pupil_id];
        const id = `passage-${row.pupil_id}`;
        return (
          <div key={row.pupil_id} className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <label htmlFor={id} className="text-sm font-medium">
                {pupilName(row)}
                {row.admission_number ? (
                  <span className="ml-2 text-xs font-normal text-[var(--muted)]">
                    {row.admission_number}
                  </span>
                ) : null}
              </label>
              <span className="text-xs text-[var(--muted)]">{text.length} characters</span>
            </div>
            <textarea
              id={id}
              value={text}
              onChange={(event) => change(row.pupil_id, event.target.value)}
              onBlur={autosave.saveNow}
              disabled={locked}
              rows={3}
              maxLength={2000}
              aria-invalid={error ? true : undefined}
              className={`w-full rounded-lg border bg-[var(--surface)] px-3 py-2 text-sm ${
                error ? "border-[var(--danger)]" : "border-[var(--border)]"
              } disabled:text-[var(--muted)]`}
            />
            {error ? (
              <span role="alert" className="text-xs text-[var(--danger)]">
                {error}
              </span>
            ) : null}
            {!locked ? (
              <div className="flex flex-wrap gap-2 text-xs">
                <button
                  type="button"
                  onClick={() => setOpenBank(openBank === row.pupil_id ? null : row.pupil_id)}
                  className="rounded-md border border-[var(--border)] px-2 py-1"
                >
                  {openBank === row.pupil_id ? "Hide phrases" : "Phrases"}
                </button>
              </div>
            ) : null}
            {openBank === row.pupil_id ? (
              <PhraseBank
                api={api}
                scope={current.code}
                pupilId={row.pupil_id}
                onPick={(phrase) =>
                  change(row.pupil_id, text.trim() === "" ? phrase : `${text.trimEnd()} ${phrase}`)
                }
              />
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
