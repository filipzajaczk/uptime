import { useEffect, useRef, useState } from "react";
import { useCreateTarget, useDeleteTarget, useUpdateTarget } from "../api/hooks";
import type { Target, TargetInput } from "../api/types";
import { EMPTY_FORM, changedFields, formFromTarget } from "../lib/targetForm";
import { TargetForm } from "./TargetForm";

interface Props {
  /** Cel do edycji; bez niego panel dodaje nowy. */
  target?: Target;
  onClose: () => void;
  onDeleted?: () => void;
}

export function TargetPanel({ target, onClose, onDeleted }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const create = useCreateTarget();
  const update = useUpdateTarget();
  const remove = useDeleteTarget();
  const [confirming, setConfirming] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  async function save(input: TargetInput) {
    if (target) {
      const changes = changedFields(target, input);
      if (Object.keys(changes).length > 0) {
        await update.mutateAsync({ id: target.id, changes });
      }
    } else {
      await create.mutateAsync(input);
    }
    onClose();
  }

  async function confirmDelete() {
    if (!target) {
      return;
    }
    setDeleteError(null);
    try {
      await remove.mutateAsync(target.id);
      onClose();
      onDeleted?.();
    } catch (error) {
      setDeleteError(error instanceof Error ? error.message : "Nie udało się usunąć celu");
    }
  }

  return (
    <dialog ref={dialog} className="panel" onClose={onClose} aria-labelledby="panel-title">
      <h2 id="panel-title">{target ? `Edytuj cel ${target.name}` : "Dodaj cel"}</h2>
      <TargetForm
        initial={target ? formFromTarget(target) : EMPTY_FORM}
        submitLabel={target ? "Zapisz zmiany" : "Dodaj cel"}
        onSubmit={save}
        onCancel={onClose}
      />
      {target && (
        <section className="danger" aria-label="Usuwanie celu">
          {confirming ? (
            <>
              <p>Usunąć ten cel razem z historią sprawdzeń i awarii? Tego nie można cofnąć.</p>
              {deleteError && (
                <p className="field-error" role="alert">
                  {deleteError}
                </p>
              )}
              <div className="actions">
                <button
                  type="button"
                  className="button is-danger"
                  onClick={confirmDelete}
                  disabled={remove.isPending}
                >
                  Usuń cel i historię
                </button>
                <button type="button" className="button" onClick={() => setConfirming(false)}>
                  Zostaw cel
                </button>
              </div>
            </>
          ) : (
            <button type="button" className="link-danger" onClick={() => setConfirming(true)}>
              Usuń cel
            </button>
          )}
        </section>
      )}
    </dialog>
  );
}
