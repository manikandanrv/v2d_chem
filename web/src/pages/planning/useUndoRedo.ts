/**
 * Phase 3h drag-undo / redo manager.
 *
 * Each successful PATCH / PATCH-bulk pushes a "reverse patch" onto
 * the undo stack — the snapshot of (id, planned_start, psm_machine_id,
 * is_locked) for every row before the mutation. ``undo()`` POSTs that
 * snapshot back via the bulk endpoint. The forward state is mirrored
 * onto the redo stack so ``redo()`` can replay.
 *
 * Stack lives in component state (per-tab) on purpose: drag-undo is a
 * fluid editing affordance, not a persistent timeline. Keep it
 * simple — fixed-depth ring buffer (50 entries by default) so a long
 * editing session doesn't blow memory.
 *
 * Convention for an "entry":
 *   {
 *     forward: [{id, planned_start, psm_machine_id, is_locked}, ...],
 *     reverse: [{id, planned_start, psm_machine_id, is_locked}, ...],
 *   }
 *
 * ``forward`` is what the planner just did; ``reverse`` is the
 * snapshot we apply to undo it. Re-applying ``forward`` is what redo
 * does.
 */

import { useCallback, useRef } from "react";

import { usePatchAssignmentsBulk, type PsmAssignmentOut } from "@/api/queries";

export interface UndoableMutation {
  forward: BulkPatchItem[];
  reverse: BulkPatchItem[];
}

export interface BulkPatchItem {
  id: string;
  planned_start?: string;
  psm_machine_id?: string;
  is_locked?: boolean;
}

const MAX_DEPTH = 50;

export function useUndoRedo() {
  const undoStack = useRef<UndoableMutation[]>([]);
  const redoStack = useRef<UndoableMutation[]>([]);
  const patchBulk = usePatchAssignmentsBulk();

  const push = useCallback((entry: UndoableMutation) => {
    undoStack.current.push(entry);
    if (undoStack.current.length > MAX_DEPTH) undoStack.current.shift();
    redoStack.current = []; // any new edit invalidates the redo stack
  }, []);

  const canUndo = () => undoStack.current.length > 0;
  const canRedo = () => redoStack.current.length > 0;

  const undo = useCallback(async (): Promise<PsmAssignmentOut[] | null> => {
    const top = undoStack.current.pop();
    if (!top) return null;
    try {
      const r = await patchBulk.mutateAsync({ items: top.reverse });
      redoStack.current.push(top);
      return r.updated;
    } catch (err) {
      // Restore the entry — the undo failed, so the user can retry.
      undoStack.current.push(top);
      throw err;
    }
  }, [patchBulk]);

  const redo = useCallback(async (): Promise<PsmAssignmentOut[] | null> => {
    const top = redoStack.current.pop();
    if (!top) return null;
    try {
      const r = await patchBulk.mutateAsync({ items: top.forward });
      undoStack.current.push(top);
      return r.updated;
    } catch (err) {
      redoStack.current.push(top);
      throw err;
    }
  }, [patchBulk]);

  /** Convert a list of pre-mutation rows + post-mutation rows into an
   *  undoable entry. ``before`` is the snapshot before the user's
   *  edit; ``after`` is what the server returned. */
  function buildEntry(
    before: PsmAssignmentOut[],
    after: PsmAssignmentOut[],
  ): UndoableMutation {
    const beforeById = new Map(before.map((b) => [b.id, b]));
    const afterById = new Map(after.map((a) => [a.id, a]));
    const ids = new Set([...beforeById.keys(), ...afterById.keys()]);
    const forward: BulkPatchItem[] = [];
    const reverse: BulkPatchItem[] = [];
    for (const id of ids) {
      const b = beforeById.get(id);
      const a = afterById.get(id);
      if (a) {
        forward.push({
          id,
          planned_start: a.planned_start ?? undefined,
          psm_machine_id: a.psm_machine_id,
          is_locked: a.is_locked,
        });
      }
      if (b) {
        reverse.push({
          id,
          planned_start: b.planned_start ?? undefined,
          psm_machine_id: b.psm_machine_id,
          is_locked: b.is_locked,
        });
      }
    }
    return { forward, reverse };
  }

  return { push, undo, redo, canUndo, canRedo, buildEntry };
}
