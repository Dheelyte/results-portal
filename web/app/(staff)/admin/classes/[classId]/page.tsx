"use client";

/**
 * What one class is taught, and by whom (ARCHITECTURE.md §4.3, §5.2, D15).
 *
 * The two assignments made here decide who can do what for the rest of the
 * term. Only the assigned subject teacher may enter scores for a
 * class-subject; the class teachers (a lead and any assistants, D131) own the
 * narrative, attendance, growth and the class teacher's comment, and the
 * lead alone the submission gate. Being class teacher of
 * a class does not grant score entry for its subjects, which is why they are
 * set separately.
 *
 * Its own route since the redesign (D104): a term's worth of authorization
 * decided on a panel with no address was a page you could not send anyone
 * to, could not reload, and could not leave with the back button.
 */

import { ClipboardList, GraduationCap, UserCog } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";

import {
  Badge,
  Button,
  Cell,
  Field,
  Notice,
  PageHeader,
  Panel,
  Row,
  Select,
  SkeletonPanel,
  SkeletonTable,
  Table,
} from "@/components/ui";
import { useAdminApi } from "@/lib/api/use-admin";
import { ROLE_LABELS } from "@/lib/format";
import { useAction, useResource } from "@/lib/use-async";

export default function ClassDetailPage() {
  const api = useAdminApi();
  const { classId } = useParams<{ classId: string }>();

  const classes = useResource(() => api!.classes(true), [api], { enabled: Boolean(api) });
  const subjects = useResource(() => api!.subjects(), [api], { enabled: Boolean(api) });
  const offerings = useResource(() => api!.classSubjects(classId), [api, classId], {
    enabled: Boolean(api),
  });
  const assignments = useResource(
    () => api!.narrativeAssignments(classId),
    [api, classId],
    { enabled: Boolean(api) },
  );
  const sections = useResource(() => api!.narrativeSections(), [api], {
    enabled: Boolean(api),
  });
  // Every staff account, not only teachers: a head teacher or an admin can
  // be assigned a class or a subject too (D123).
  const staff = useResource(() => api!.users(), [api], { enabled: Boolean(api) });
  const teachers = {
    ...staff,
    data: (staff.data ?? [])
      .filter((account) => account.role !== "parent")
      .sort(
        (a, b) =>
          Number(a.role !== "teacher") - Number(b.role !== "teacher") ||
          a.full_name.localeCompare(b.full_name),
      ),
  };
  // The lead first, then any assistants (D131).
  const classTeachers = useResource(() => api!.classTeachers(classId), [api, classId], {
    enabled: Boolean(api),
  });
  const lead = (classTeachers.data ?? []).find((row) => row.is_lead) ?? null;
  const assistants = (classTeachers.data ?? []).filter((row) => !row.is_lead);

  const action = useAction(() => {
    offerings.reload();
    assignments.reload();
    classTeachers.reload();
  });

  const [chosen, setChosen] = useState<Set<string> | null>(null);
  const [assistantChoice, setAssistantChoice] = useState("");

  const schoolClass = (classes.data ?? []).find((item) => item.id === classId) ?? null;
  const activeTeachers = (teachers.data ?? []).filter((teacher) => teacher.is_active);

  const offeringBySubject = new Map((offerings.data ?? []).map((row) => [row.subject_id, row]));
  const offered = new Set(offeringBySubject.keys());

  /**
   * Active teachers, plus the assigned one if their account has since been
   * deactivated — otherwise the dropdown would silently show someone else.
   */
  const teacherOptions = (assignedId: string | null | undefined) => {
    const assigned = (teachers.data ?? []).find((teacher) => teacher.id === assignedId);
    const listed = assigned && !assigned.is_active ? [...activeTeachers, assigned] : activeTeachers;
    return listed.map((teacher) => (
      <option key={teacher.id} value={teacher.id}>
        {teacher.full_name}
        {teacher.role === "teacher" ? "" : ` (${ROLE_LABELS[teacher.role]})`}
        {teacher.is_active ? "" : " (deactivated)"}
      </option>
    ));
  };
  const selection = chosen ?? offered;
  const scored = (subjects.data ?? []).filter((subject) => !subject.is_group);
  const headings = (subjects.data ?? []).filter((subject) => subject.is_group);

  const crumbs = [
    { label: "Classes", href: "/admin/classes" },
    { label: schoolClass?.name ?? "Class" },
  ];

  if (!api || classes.loading) {
    return (
      <>
        <PageHeader
          breadcrumbs={crumbs}
          back={{ href: "/admin/classes", label: "Classes" }}
          title="Class"
        />
        <SkeletonPanel rows={3} label="Loading the class…" />
        <SkeletonPanel rows={6} />
      </>
    );
  }

  if (classes.error) {
    return (
      <>
        <PageHeader
          breadcrumbs={crumbs}
          back={{ href: "/admin/classes", label: "Classes" }}
          title="Class"
        />
        <Notice>{classes.error}</Notice>
      </>
    );
  }

  if (!schoolClass) {
    return (
      <>
        <PageHeader
          breadcrumbs={crumbs}
          back={{ href: "/admin/classes", label: "Classes" }}
          title="Class"
        />
        <Notice tone="info">
          That class no longer exists. Pick one from the list of classes.
        </Notice>
      </>
    );
  }

  return (
    <>
      <PageHeader
        breadcrumbs={crumbs}
        back={{ href: "/admin/classes", label: "Classes" }}
        title={schoolClass.name}
        description="Who teaches what, and who writes the card."
        badge={schoolClass.is_active ? null : <Badge tone="bad">Inactive</Badge>}
      />

      <div className="flex flex-col gap-2">
        <Notice>{action.error}</Notice>
        <Notice tone="success">{action.success}</Notice>
      </div>

      <Panel
        title="Class teachers"
        icon={UserCog}
        description="The lead and any assistants write the narrative sections, record attendance and growth, and write the class teacher's comment. Only the lead submits the class for review, and only the lead's name prints on the card."
      >
        {teachers.loading || classTeachers.loading ? (
          <SkeletonTable rows={2} columns={2} label="Loading the teachers…" />
        ) : (
          <div className="flex max-w-xl flex-col gap-4">
            {classTeachers.error ? <Notice>{classTeachers.error}</Notice> : null}
            <div className="max-w-sm">
              <Field label="Lead class teacher">
                <Select
                  value={lead?.teacher_user_id ?? ""}
                  disabled={action.busy}
                  onChange={(event) => {
                    const teacherId = event.target.value;
                    if (!teacherId) return;
                    void action.run(
                      () => api.setClassTeacher(classId, teacherId),
                      "Lead class teacher set.",
                    );
                  }}
                >
                  {/* Only until someone is set: a lead is replaced, never cleared. */}
                  {lead ? null : <option value="">Choose a teacher…</option>}
                  {teacherOptions(lead?.teacher_user_id)}
                </Select>
              </Field>
            </div>

            <div className="flex flex-col gap-2">
              <p className="text-sm font-medium">Assistant class teachers</p>
              {assistants.length === 0 ? (
                <p className="text-sm text-[var(--muted)]">None.</p>
              ) : (
                <ul className="flex flex-col gap-1.5">
                  {assistants.map((row) => {
                    const person = (teachers.data ?? []).find(
                      (teacher) => teacher.id === row.teacher_user_id,
                    );
                    const name = person?.full_name ?? "Unknown account";
                    return (
                      <li
                        key={row.id}
                        className="flex items-center justify-between gap-3 rounded-lg border border-[var(--border)] px-3 py-2 text-sm"
                      >
                        <span>
                          {name}
                          {person && !person.is_active ? " (deactivated)" : ""}
                        </span>
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={action.busy}
                          onClick={() =>
                            void action.run(
                              () => api.removeAssistantClassTeacher(classId, row.teacher_user_id),
                              `${name} is no longer an assistant class teacher.`,
                            )
                          }
                        >
                          Remove
                        </Button>
                      </li>
                    );
                  })}
                </ul>
              )}
              {lead ? (
                <div className="flex max-w-sm items-end gap-2">
                  <Field label="Add an assistant">
                    <Select
                      value={assistantChoice}
                      disabled={action.busy}
                      onChange={(event) => setAssistantChoice(event.target.value)}
                    >
                      <option value="">Choose a teacher…</option>
                      {activeTeachers
                        .filter(
                          (teacher) =>
                            !(classTeachers.data ?? []).some(
                              (row) => row.teacher_user_id === teacher.id,
                            ),
                        )
                        .map((teacher) => (
                          <option key={teacher.id} value={teacher.id}>
                            {teacher.full_name}
                            {teacher.role === "teacher" ? "" : ` (${ROLE_LABELS[teacher.role]})`}
                          </option>
                        ))}
                    </Select>
                  </Field>
                  <Button
                    disabled={action.busy || !assistantChoice}
                    onClick={() => {
                      const teacherId = assistantChoice;
                      setAssistantChoice("");
                      void action.run(
                        () => api.addAssistantClassTeacher(classId, teacherId),
                        "Assistant class teacher added.",
                      );
                    }}
                  >
                    Add
                  </Button>
                </div>
              ) : (
                <p className="text-sm text-[var(--muted)]">
                  Choose the lead first; then assistants can be added.
                </p>
              )}
            </div>
          </div>
        )}
      </Panel>

      <Panel
        title="Subjects taught"
        icon={GraduationCap}
        description={
          <>
            Tick what this class is taught, then choose who teaches each subject — only that
            teacher can enter its scores. Group headings are not listed: they print on the card and carry no scores (R7).
            {headings.length
              ? ` ${headings.map((heading) => heading.name).join(", ")} ${
                  headings.length === 1 ? "is a heading" : "are headings"
                }.`
              : ""}
          </>
        }
      >
        {subjects.loading || offerings.loading ? (
          <SkeletonTable rows={6} columns={3} label="Loading the subjects…" />
        ) : (
          <>
            {subjects.error ? <Notice>{subjects.error}</Notice> : null}

            <Table head={["Taught", "Subject", "Teacher"]} empty="No subjects yet.">
              {scored.map((subject) => {
                const offering = offeringBySubject.get(subject.id);
                const checked = selection.has(subject.id);
                return (
                  <Row key={subject.id}>
                    <Cell className="w-16">
                      <input
                        type="checkbox"
                        aria-label={`${subject.name} is taught`}
                        checked={checked}
                        onChange={(event) => {
                          const next = new Set(selection);
                          if (event.target.checked) next.add(subject.id);
                          else next.delete(subject.id);
                          setChosen(next);
                        }}
                      />
                    </Cell>
                    <Cell>
                      <span className="flex items-center gap-2">
                        <span className="font-medium">{subject.name}</span>
                        {subject.is_specialist ? <Badge tone="warn">Specialist</Badge> : null}
                      </span>
                    </Cell>
                    <Cell className="w-72">
                      {offering && checked ? (
                        <Select
                          aria-label={`Teacher for ${subject.name}`}
                          value={offering.teacher_user_id ?? ""}
                          disabled={action.busy}
                          onChange={(event) => {
                            const teacherId = event.target.value;
                            if (!teacherId) return;
                            void action.run(
                              () => api.setSubjectTeacher(offering.id, teacherId),
                              `${subject.name} assigned.`,
                            );
                          }}
                        >
                          {/* Offered only until someone is assigned: the API
                              replaces a teacher but never leaves it empty. */}
                          {offering.teacher_user_id ? null : (
                            <option value="">Choose a teacher…</option>
                          )}
                          {teacherOptions(offering.teacher_user_id)}
                        </Select>
                      ) : (
                        <span className="text-sm text-[var(--muted)]">
                          {checked ? "Save the subject list to choose" : "—"}
                        </span>
                      )}
                    </Cell>
                  </Row>
                );
              })}
            </Table>

            <Button
              className="mt-4"
              loading={action.busy}
              disabled={chosen === null}
              onClick={async () => {
                const ordered = scored
                  .filter((subject) => selection.has(subject.id))
                  .map((subject) => subject.id);
                const saved = await action.run(
                  () => api.setClassSubjects(classId, ordered),
                  "Subject list saved.",
                );
                if (saved) setChosen(null);
              }}
            >
              Save subject list
            </Button>
          </>
        )}
      </Panel>

      <Panel
        title="Who writes each narrative section"
        icon={ClipboardList}
        description="Each subject's passage is written by the teacher chosen for that subject above — a subject with no teacher can't be written until one is chosen. The sections below are the class teacher's unless you hand one to someone else."
      >
        {sections.loading || assignments.loading ? (
          <SkeletonTable rows={6} columns={2} label="Loading the sections…" />
        ) : (
          <Table head={["Section", "Written by"]} empty="No narrative sections yet.">
            {(sections.data ?? [])
              .filter((section) => section.is_active && !section.subject_id)
              .map((section) => {
                const assigned = (assignments.data ?? []).find(
                  (row) => row.section_id === section.id,
                );
                return (
                  <Row key={section.id}>
                    <Cell>
                      {section.group_label ? (
                        <span className="text-[var(--muted)]">{section.group_label}: </span>
                      ) : null}
                      <span className="font-medium">{section.label}</span>
                    </Cell>
                    <Cell>
                      <Select
                        aria-label={`Who writes ${section.label}`}
                        value={assigned?.teacher_user_id ?? ""}
                        disabled={action.busy}
                        onChange={(event) =>
                          void action.run(
                            () =>
                              api.setNarrativeAssignments(classId, {
                                assignments: [
                                  {
                                    section_id: section.id,
                                    teacher_user_id: event.target.value || null,
                                  },
                                ],
                              }),
                            "Saved.",
                          )
                        }
                      >
                        <option value="">The class teacher</option>
                        {activeTeachers.map((teacher) => (
                          <option key={teacher.id} value={teacher.id}>
                            {teacher.full_name}
                            {teacher.role === "teacher" ? "" : ` (${ROLE_LABELS[teacher.role]})`}
                          </option>
                        ))}
                      </Select>
                    </Cell>
                  </Row>
                );
              })}
          </Table>
        )}
      </Panel>
    </>
  );
}
