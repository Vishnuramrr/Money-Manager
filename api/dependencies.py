"""Bind routes to the server-configured finance service."""

from typing import Annotated

from fastapi import Depends, Request

from core.finance_service import FinanceService


def get_service(request: Request) -> FinanceService:
    return request.app.state.finance_service


Service = Annotated[FinanceService, Depends(get_service)]
