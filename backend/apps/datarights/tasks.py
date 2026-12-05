"""Export jobs and the deletion sweep (PRD sections 121 and 122)."""

from __future__ import annotations

import structlog
from celery import shared_task
from django.utils import timezone

from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)


@shared_task(name="apps.datarights.tasks.run_export", bind=True, max_retries=0)
def run_export(self, export_id: int) -> str:
    from apps.datarights import export as exporter
    from apps.datarights.models import DataExport, ExportStatus

    with unscoped():
        row = DataExport.all_objects.select_related("organization").filter(pk=export_id).first()
        if row is None or row.status not in {ExportStatus.QUEUED, ExportStatus.RUNNING}:
            return "skipped"
        row.status = ExportStatus.RUNNING
        row.save(update_fields=["status", "updated_at"])
        try:
            exporter.build(organization=row.organization, export=row)
        except Exception as exc:
            row.status = ExportStatus.FAILED
            row.error = f"{type(exc).__name__}"[:300]
            row.save(update_fields=["status", "error", "updated_at"])
            logger.error("export_failed", error=type(exc).__name__)
            return "failed"
    return "ready"


@shared_task(name="apps.datarights.tasks.expire_exports", bind=True, max_retries=0)
def expire_exports(self) -> int:
    """Delete downloads past their week. A copy of everything a customer has is
    not something to leave lying in a bucket."""
    from apps.datarights import export as exporter
    from apps.datarights.models import DataExport, ExportStatus

    n = 0
    with unscoped():
        for row in DataExport.all_objects.filter(
            status=ExportStatus.READY, expires_at__lte=timezone.now()
        ):
            exporter.remove_file(row)
            row.status = ExportStatus.EXPIRED
            row.storage_key = ""
            row.save(update_fields=["status", "storage_key", "updated_at"])
            n += 1
    return n


@shared_task(name="apps.datarights.tasks.run_due_deletions", bind=True, max_retries=0)
def run_due_deletions(self) -> dict[str, int]:
    from apps.datarights import deletion

    done = failed = 0
    for req in deletion.due_requests():
        try:
            deletion.execute(req)
            done += 1
        except Exception:
            failed += 1
    return {"deleted": done, "failed": failed}
