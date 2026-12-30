from fastapi import APIRouter, Query, Response
from api.dependencies import Service
from api.schemas import Month
from core.insights import financial_insights

router = APIRouter(tags=["Insights and backup"])


def monetary_strings(value):
    if isinstance(value, dict):
        return {key: str(item) if key.endswith("_minor") and item is not None else monetary_strings(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [monetary_strings(item) for item in value]
    return value


@router.get("/insights")
def insights(service: Service, month: Month, months: int = Query(6, ge=1, le=12, description="1, 3, 6 or 12 months")):
    return monetary_strings(financial_insights(service, month, periods=months))


@router.get("/data/backup")
def backup(service: Service):
    payload = service.ledger_backup()
    return Response(payload, media_type="application/zip", headers={
        "Content-Disposition": 'attachment; filename="smart-finance-ledger.zip"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
