/**
 * Phase 3f / 3g resource-view Gantt — vis-timeline.
 *
 * Phase 3f baseline: rows = machines, bars = assignments, drag a
 * single bar to reschedule (horizontal = new start, vertical drop =
 * new machine).
 *
 * Phase 3g additions:
 *   1. Multi-select. Hold Ctrl/Cmd to add to the selection. Dragging
 *      any selected bar emits the same delta to every other selected
 *      bar via the bulk-patch endpoint.
 *   2. ``filterIds`` prop — when set, every bar not in the set is
 *      faded out so the planner can focus on a heatmap-cell drill-
 *      down (clicking a hot day on the PCM heatmap filters the
 *      timeline to the assignments contributing the load).
 */

import { useEffect, useMemo, useRef } from "react";
import "vis-timeline/styles/vis-timeline-graph2d.min.css";
import { DataSet, type IdType } from "vis-data";
import { Timeline, type DataItem, type DataGroup, type TimelineOptions } from "vis-timeline";

import {
  PsmAssignmentOut,
  PsmJobOut,
  PsmLoadByFamilyOut,
  PsmMachineOut,
  usePatchAssignment,
  usePatchAssignmentsBulk,
} from "@/api/queries";
import { useToast } from "@/components/ui/toaster";

export type PsmGroupBy = "machine" | "step";

interface Props {
  assignments: PsmAssignmentOut[];
  machines: PsmMachineOut[];
  jobs: PsmJobOut[];
  /** Phase 3g — when set, only bars in the set render full-opacity. */
  filterIds?: Set<string> | null;
  /**
   * Phase 3h — called after a successful drag with the before/after
   * snapshots of the affected rows so the parent can push an undoable
   * entry onto the undo stack.
   */
  onMutationCommitted?: (
    before: PsmAssignmentOut[],
    after: PsmAssignmentOut[],
  ) => void;
  /** Phase 3l.2 — assignment ids on the critical path get a red border
   *  + label badge so the planner sees the chain that drives makespan. */
  criticalPathIds?: Set<string> | null;
  /** Phase 3l.3 — "machine" rows = one per machine (existing default);
   *  "step" rows = one per process_family with nested machine
   *  sub-rows expanded by default. */
  groupBy?: PsmGroupBy;
  /** Phase 3l.3 — aggregated load buckets to paint as background
   *  items on the family rows (only used when ``groupBy === "step"``). */
  loadByFamily?: PsmLoadByFamilyOut | null;
}

export function PsmTimeline({
  assignments,
  machines,
  jobs,
  filterIds,
  onMutationCommitted,
  criticalPathIds,
  groupBy = "machine",
  loadByFamily,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const timelineRef = useRef<Timeline | null>(null);
  const itemsDsRef = useRef<DataSet<DataItem> | null>(null);
  const groupsDsRef = useRef<DataSet<DataGroup> | null>(null);
  const assignmentsRef = useRef<PsmAssignmentOut[]>(assignments);
  assignmentsRef.current = assignments;
  const filterRef = useRef<Set<string> | null>(filterIds ?? null);
  filterRef.current = filterIds ?? null;
  const cpRef = useRef<Set<string> | null>(criticalPathIds ?? null);
  cpRef.current = criticalPathIds ?? null;
  const onMutationRef = useRef<typeof onMutationCommitted>(onMutationCommitted);
  onMutationRef.current = onMutationCommitted;

  const patch = usePatchAssignment();
  const patchBulk = usePatchAssignmentsBulk();
  const toast = useToast();

  const jobByIdRef = useRef<Map<string, PsmJobOut>>(new Map());
  jobByIdRef.current = useMemo(() => {
    const m = new Map<string, PsmJobOut>();
    jobs.forEach((j) => m.set(j.id, j));
    return m;
  }, [jobs]);

  useEffect(() => {
    if (!containerRef.current || timelineRef.current) return;

    const items = new DataSet<DataItem>();
    const groups = new DataSet<DataGroup>();
    itemsDsRef.current = items;
    groupsDsRef.current = groups;

    const options: TimelineOptions = {
      stack: false,
      orientation: { axis: "top" },
      editable: {
        add: false,
        remove: false,
        updateTime: true,
        updateGroup: true,
      },
      multiselect: true,
      multiselectPerGroup: false,
      margin: { item: 4, axis: 8 },
      groupHeightMode: "fixed",
      zoomMin: 1000 * 60 * 60,
      zoomMax: 1000 * 60 * 60 * 24 * 60,
      onMove: (item, callback) => {
        const movedId = String(item.id);
        const start = item.start instanceof Date ? item.start : new Date(item.start);
        const groupId = item.group ? String(item.group) : undefined;

        const tl = timelineRef.current;
        const selected = tl ? tl.getSelection().map(String) : [movedId];
        const otherSelected = selected.filter((s) => s !== movedId);

        const movedOriginal = assignmentsRef.current.find((a) => a.id === movedId);
        const movedOriginalStart = movedOriginal?.planned_start
          ? new Date(movedOriginal.planned_start)
          : null;
        const movedOriginalMachine = movedOriginal?.psm_machine_id;
        const startDeltaMs = movedOriginalStart
          ? start.getTime() - movedOriginalStart.getTime()
          : 0;
        const machineChanged = groupId && movedOriginalMachine && groupId !== movedOriginalMachine;

        // Single-bar fast path keeps the cheaper PATCH for the common case.
        if (otherSelected.length === 0) {
          // Snapshot before — used by the parent's undo stack.
          const before = movedOriginal ? [movedOriginal] : [];
          patch
            .mutateAsync({
              id: movedId,
              patch: {
                planned_start: start.toISOString(),
                psm_machine_id: groupId,
              },
            })
            .then((updated) => {
              toast.success("Rescheduled.");
              items.update({
                id: updated.id,
                start: updated.planned_start ? new Date(updated.planned_start) : start,
                end: updated.planned_end ? new Date(updated.planned_end) : undefined,
                group: updated.psm_machine_id,
                className: barClass(updated, filterRef.current, cpRef.current),
              });
              onMutationRef.current?.(before, [updated]);
              callback(item);
            })
            .catch((err) => {
              toast.errorFromApi(err);
              callback(null);
            });
          return;
        }

        // Multi-select bulk path. Compute one delta per selected
        // bar based on its own original start (plus the group hop
        // applied uniformly when the dragged bar changed machine).
        const items_payload: Array<{
          id: string;
          planned_start?: string;
          psm_machine_id?: string;
        }> = [];
        for (const sid of selected) {
          const original = assignmentsRef.current.find((a) => a.id === sid);
          if (!original) continue;
          const origStart = original.planned_start ? new Date(original.planned_start) : null;
          const newStart = origStart ? new Date(origStart.getTime() + startDeltaMs) : null;
          items_payload.push({
            id: sid,
            ...(newStart ? { planned_start: newStart.toISOString() } : {}),
            ...(machineChanged ? { psm_machine_id: groupId! } : {}),
          });
        }

        // Snapshot before — every selected bar's pre-mutation state.
        const before = selected
          .map((sid) => assignmentsRef.current.find((a) => a.id === sid))
          .filter((x): x is PsmAssignmentOut => Boolean(x));

        patchBulk
          .mutateAsync({ items: items_payload })
          .then(({ updated }) => {
            toast.success(`Rescheduled ${updated.length} bars.`);
            for (const u of updated) {
              items.update({
                id: u.id,
                start: u.planned_start ? new Date(u.planned_start) : undefined,
                end: u.planned_end ? new Date(u.planned_end) : undefined,
                group: u.psm_machine_id,
                className: barClass(u, filterRef.current, cpRef.current),
              });
            }
            onMutationRef.current?.(before, updated);
            callback(item);
          })
          .catch((err) => {
            toast.errorFromApi(err);
            callback(null);
          });
      },
    };

    timelineRef.current = new Timeline(containerRef.current, items, groups, options);

    return () => {
      timelineRef.current?.destroy();
      timelineRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Sync data when props change. Two layouts:
  //
  //   groupBy === "machine" → rows are machines (existing behaviour).
  //   groupBy === "step"    → rows are process_families with each
  //                           machine in that family as a nested
  //                           sub-row. Family rows also paint
  //                           aggregated load bars (background items)
  //                           from ``loadByFamily``.
  //
  // Bars (assignments) are still pinned to their machine sub-row in
  // step mode, so vertical drop on a machine still works the same way.
  useEffect(() => {
    const items = itemsDsRef.current;
    const groups = groupsDsRef.current;
    if (!items || !groups) return;

    groups.clear();
    items.clear();

    // Job → process_family lookup so step-mode rows can group machines.
    const familyForMachine = new Map<string, string>();
    for (const a of assignments) {
      const j = jobByIdRef.current.get(a.psm_job_id);
      if (j && a.psm_machine_id && !familyForMachine.has(a.psm_machine_id)) {
        familyForMachine.set(a.psm_machine_id, j.process_family);
      }
    }

    if (groupBy === "step") {
      const families = new Map<string, string[]>();
      for (const m of machines) {
        const fam = familyForMachine.get(m.id) ?? "—";
        if (!families.has(fam)) families.set(fam, []);
        families.get(fam)!.push(m.id);
      }
      const groupRows: DataGroup[] = [];
      for (const [fam, machineIds] of families) {
        groupRows.push({
          id: `family:${fam}`,
          content: `<strong>${fam}</strong>`,
          nestedGroups: machineIds as IdType[],
          showNested: true,
        } as DataGroup);
      }
      for (const m of machines) {
        groupRows.push({
          id: m.id as IdType,
          content: `${m.code} · ${m.name}`,
        });
      }
      groups.add(groupRows);

      // Family-level load buckets — vis-timeline ``type: 'background'``
      // paints behind real items so the planner sees the load mass
      // without obscuring the per-job bars.
      if (loadByFamily && loadByFamily.buckets.length > 0) {
        const bucketMs = loadByFamily.bucket_minutes * 60_000;
        const cap = loadByFamily.bucket_minutes; // bucket capacity per machine
        items.add(
          loadByFamily.buckets.map<DataItem>((b, i) => {
            const start = new Date(b.bucket_start);
            const end = new Date(start.getTime() + bucketMs);
            const minutes = Number(b.minutes);
            const intensity = Math.min(1, minutes / cap);
            // amber → rose ramp matches PCM heatmap colour vocabulary.
            const color = intensity < 0.8
              ? `rgba(245, 158, 11, ${0.18 + 0.4 * intensity})`
              : `rgba(225, 29, 72, ${0.25 + 0.5 * (intensity - 0.8) / 0.2})`;
            return {
              id: `load:${b.process_family}:${start.getTime()}`,
              group: `family:${b.process_family}`,
              start,
              end,
              type: "background",
              style: `background-color:${color};`,
              title: `${b.process_family} · ${start.toLocaleString()} → ${end.toLocaleString()}\nLoad: ${minutes.toFixed(1)} min`,
              // Negative-i ordering keeps these behind the regular bars.
              subgroup: `bg-${i}`,
            } as DataItem;
          }),
        );
      }
    } else {
      // Default machine-row layout.
      groups.add(
        machines.map<DataGroup>((m) => ({
          id: m.id as IdType,
          content: `${m.code} · ${m.name}`,
        })),
      );
    }

    items.add(
      assignments
        .filter((a) => a.planned_start && a.planned_end)
        .map<DataItem>((a) => {
          const job = jobByIdRef.current.get(a.psm_job_id);
          const code = job?.code ?? a.id.slice(0, 6);
          return {
            id: a.id,
            group: a.psm_machine_id,
            content: `${a.is_locked ? "📌 " : ""}${code}`,
            start: new Date(a.planned_start as string),
            end: new Date(a.planned_end as string),
            className: barClass(a, filterIds ?? null, criticalPathIds ?? null),
            title: tooltipFor(a, job),
          };
        }),
    );

    if (assignments.length > 0 && timelineRef.current) {
      timelineRef.current.fit({ animation: false });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assignments, machines, groupBy, loadByFamily]);

  // Filter / critical-path changes: re-classify every bar without
  // re-creating the dataset so the planner's zoom + selection state
  // survive the toggle.
  useEffect(() => {
    const items = itemsDsRef.current;
    if (!items) return;
    for (const a of assignments) {
      items.update({
        id: a.id,
        className: barClass(a, filterIds ?? null, criticalPathIds ?? null),
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterIds, criticalPathIds]);

  return <div ref={containerRef} className="psm-timeline h-[480px] w-full" />;
}

function barClass(
  a: PsmAssignmentOut,
  filter: Set<string> | null,
  cp: Set<string> | null = null,
): string {
  const parts = ["psm-bar"];
  if (a.is_locked) parts.push("psm-bar--locked");
  if (a.is_late) parts.push("psm-bar--late");
  if (filter && !filter.has(a.id)) parts.push("psm-bar--dim");
  // Phase 3l.2 — bars on the critical path get a red border so the
  // planner sees the chain that drives makespan, even when not in
  // focus.
  if (cp && cp.has(a.id)) parts.push("psm-bar--cp");
  return parts.join(" ");
}

function tooltipFor(a: PsmAssignmentOut, job: PsmJobOut | undefined): string {
  const lines = [
    `Job: ${job?.code ?? a.psm_job_id.slice(0, 8)}`,
    `Required: ${job?.required_minutes ?? "?"} min`,
    `Sequence: #${a.sequence_in_machine}`,
    `Changeover: ${a.changeover_minutes} min`,
  ];
  if (a.is_locked) lines.push("📌 Locked (manual edit)");
  if (a.is_late) lines.push("⚠ Late vs. due-date");
  return lines.join("\n");
}
