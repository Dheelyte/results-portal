/**
 * The teacher surface of ARCHITECTURE.md §7, as typed functions.
 *
 * Types are the generated ones throughout; this file adds no shapes of its
 * own (CLAUDE.md, Conventions).
 */

import { request, type Schemas } from "./client";

export type Workload = Schemas["WorkloadRead"];
export type Assignment = Schemas["AssignmentRead"];
export type TermSummary = Schemas["TermSummary"];
export type PeriodSummary = Schemas["PeriodSummary"];
export type Sheet = Schemas["SheetRead"];
export type SheetRow = Schemas["EntryRead"];
export type Maxima = Schemas["MaximaRead"];
export type ScoreColumn = keyof Omit<Schemas["EntryRow"], "pupil_id">;
export type EntryRow = Schemas["EntryRow"];
export type TermHalf = PeriodSummary["half"];

export type ClassNarrative = Schemas["ClassNarrativeRead"];
export type PupilNarrative = Schemas["PupilNarrativeRead"];
export type Passage = Schemas["PassageRead"];
export type PassageSave = Schemas["PassageSave"];
export type NarrativeProgress = Schemas["NarrativeProgressRead"];
/** One subject's passage for a whole class, by its teacher (D130). */
export type SubjectNarrative = Schemas["SubjectNarrativeRead"];
export type SubjectPassageSave = Schemas["SubjectPassageSave"];
export type ClassAttendance = Schemas["ClassAttendanceRead"];
export type AttendanceRow = Schemas["AttendanceRead"];
export type ClassGrowth = Schemas["ClassGrowthRead"];
export type GrowthRow = Schemas["GrowthRead"];
export type ClassComments = Schemas["ClassCommentsRead"];
export type CommentRow = Schemas["PupilCommentRead"];
/** The early-years form's header lines (D128). */
export type EarlyYearsDetails = Schemas["ClassEarlyYearsDetailsRead"];
export type Dominance = Schemas["Dominance"];
export type Phrase = Schemas["PhraseRead"];
export type ClassSummary = Schemas["ClassSummary"];
export type Progress = Schemas["ProgressRead"];
export type SheetProgress = Schemas["SheetProgressRead"];
export type PupilProgress = Schemas["PupilProgressRead"];
export type OutstandingItem = Schemas["OutstandingItem"];
export type ProposedPupil = Schemas["PupilRead"];

export function teacherApi(token: string) {
  return {
    /** The current term by default — §5.2 gives the calendar to the admin. */
    workload: (termId?: string, signal?: AbortSignal) =>
      request<Workload>("/my/assignments", { token, signal, query: { term_id: termId } }),

    sheet: (classSubjectId: string, assessmentPeriodId: string, signal?: AbortSignal) =>
      request<Sheet>(`/class-subjects/${classSubjectId}/entries`, {
        token,
        signal,
        query: { assessment_period_id: assessmentPeriodId },
      }),

    /** The main write path. Applied all or none; per-row errors come back. */
    saveEntries: (classSubjectId: string, assessmentPeriodId: string, rows: EntryRow[]) =>
      request<Sheet>(`/class-subjects/${classSubjectId}/entries`, {
        method: "PUT",
        token,
        body: { assessment_period_id: assessmentPeriodId, rows },
      }),

    /* --- The narrative (§8.2) ---------------------------------------- */

    classNarrative: (classId: string, termId: string, signal?: AbortSignal) =>
      request<ClassNarrative>(`/classes/${classId}/narrative`, {
        token,
        signal,
        query: { term_id: termId },
      }),

    pupilNarrative: (pupilId: string, termId: string, signal?: AbortSignal) =>
      request<PupilNarrative>(`/pupils/${pupilId}/narrative`, {
        token,
        signal,
        query: { term_id: termId },
      }),

    savePupilNarrative: (pupilId: string, termId: string, passages: PassageSave[]) =>
      request<PupilNarrative>(`/pupils/${pupilId}/narrative`, {
        method: "PUT",
        token,
        query: { term_id: termId },
        body: { passages },
      }),

    subjectNarrative: (classSubjectId: string, termId: string, signal?: AbortSignal) =>
      request<SubjectNarrative>(`/class-subjects/${classSubjectId}/narrative`, {
        token,
        signal,
        query: { term_id: termId },
      }),

    saveSubjectNarrative: (classSubjectId: string, termId: string, rows: SubjectPassageSave[]) =>
      request<SubjectNarrative>(`/class-subjects/${classSubjectId}/narrative`, {
        method: "PUT",
        token,
        query: { term_id: termId },
        body: { rows },
      }),

    /** The phrase bank, active entries only, optionally for one section. */
    /** With a pupil, {name} and the pronouns come back filled in (D132). */
    phrases: (scope?: string, signal?: AbortSignal, pupilId?: string) =>
      request<Phrase[]>("/phrases", { token, signal, query: { scope, pupil_id: pupilId } }),

    /* --- Attendance, growth and the comment (§4.7, §1.6) ------------- */

    attendance: (classId: string, termId: string, signal?: AbortSignal) =>
      request<ClassAttendance>(`/classes/${classId}/attendance`, {
        token,
        signal,
        query: { term_id: termId },
      }),

    saveAttendance: (
      classId: string,
      termId: string,
      rows: Schemas["AttendanceSaveRow"][],
    ) =>
      request<ClassAttendance>(`/classes/${classId}/attendance`, {
        method: "PUT",
        token,
        query: { term_id: termId },
        body: { rows },
      }),

    growth: (classId: string, termId: string, signal?: AbortSignal) =>
      request<ClassGrowth>(`/classes/${classId}/growth`, {
        token,
        signal,
        query: { term_id: termId },
      }),

    saveGrowth: (classId: string, termId: string, rows: Schemas["GrowthSaveRow"][]) =>
      request<ClassGrowth>(`/classes/${classId}/growth`, {
        method: "PUT",
        token,
        query: { term_id: termId },
        body: { rows },
      }),

    /* --- §8.3's progress page and R10's gate ------------------------- */

    progress: (classId: string, termId: string, signal?: AbortSignal) =>
      request<Progress>(`/classes/${classId}/progress`, {
        token,
        signal,
        query: { term_id: termId },
      }),

    /** 422 with `outstanding` when R10 refuses; 403 if not the class teacher. */
    submitClass: (classId: string, termId: string) =>
      request<Progress>(`/classes/${classId}/submit`, {
        method: "POST",
        token,
        query: { term_id: termId },
      }),

    comments: (classId: string, termId: string, signal?: AbortSignal) =>
      request<ClassComments>(`/classes/${classId}/comments`, {
        token,
        signal,
        query: { term_id: termId },
      }),

    saveComments: (classId: string, termId: string, rows: Schemas["CommentSaveRow"][]) =>
      request<ClassComments>(`/classes/${classId}/comments`, {
        method: "PUT",
        token,
        query: { term_id: termId },
        body: { rows },
      }),

    /* --- The early-years form's header (D128) ------------------------- */
    earlyYearsDetails: (classId: string, termId: string, signal?: AbortSignal) =>
      request<EarlyYearsDetails>(`/classes/${classId}/early-years-details`, {
        token,
        signal,
        query: { term_id: termId },
      }),

    saveEarlyYearsDetails: (
      classId: string,
      termId: string,
      rows: Schemas["EarlyYearsDetailsRow"][],
    ) =>
      request<EarlyYearsDetails>(`/classes/${classId}/early-years-details`, {
        method: "PUT",
        token,
        query: { term_id: termId },
        body: { rows },
      }),

    /* --- Pupils the class teacher adds, for an admin to approve (D125) --- */
    proposedPupils: (classId: string, signal?: AbortSignal) =>
      request<ProposedPupil[]>(`/classes/${classId}/pupils/proposed`, { token, signal }),
    proposePupil: (classId: string, body: Schemas["PupilProposal"]) =>
      request<ProposedPupil>(`/classes/${classId}/pupils`, { method: "POST", token, body }),
  };
}

export type TeacherApi = ReturnType<typeof teacherApi>;
