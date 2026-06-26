/**
 * Edit / Delete inline action buttons used by every master-data row.
 * Centralised here so a styling tweak (icon-only? menu? confirmation
 * inline?) is a one-file change across the four CRUD surfaces.
 */

import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";

export function RowActions({
  onEdit,
  onDelete,
  busy = false,
}: {
  onEdit: () => void;
  onDelete: () => void;
  busy?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex justify-end gap-1">
      <Button size="sm" variant="outline" onClick={onEdit} disabled={busy}>
        {t("masters.edit")}
      </Button>
      <Button size="sm" variant="destructive" onClick={onDelete} disabled={busy}>
        {t("masters.delete")}
      </Button>
    </div>
  );
}
