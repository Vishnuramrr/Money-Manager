"""Expose stable HTTP errors without including raw input values or SQL details."""

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from core import errors


def error_response(status, code, message, fields=None, headers=None):
    error = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return JSONResponse(status_code=status, content={"error": error}, headers=headers)


async def domain_error(request, error):
    mapping = {
        errors.RecordNotFound: (404, "not_found"),
        errors.OwnershipViolation: (404, "not_found"),
        errors.InvalidInput: (422, "invalid_input"),
        errors.InvalidAccountReference: (422, "invalid_account"),
        errors.DuplicateRecord: (409, "duplicate"),
        errors.StaleRevision: (409, "stale_revision"),
        errors.DatabaseIntegrityError: (409, "integrity_error"),
        errors.DatabaseContention: (503, "database_busy"),
        errors.DatabaseUnavailable: (503, "database_unavailable"),
    }
    status, code = mapping.get(type(error), (500, "internal_error"))
    message = str(error) if status != 500 else "The operation could not be completed."
    return error_response(status, code, message)


async def validation_error(request, error: RequestValidationError):
    fields = [
        {"field": ".".join(map(str, issue["loc"][1:])), "message": issue["msg"]}
        for issue in error.errors()
    ]
    return error_response(422, "validation_error", "Check the highlighted input and try again.", fields)


async def http_error(request, error: HTTPException):
    return error_response(error.status_code, "http_error", str(error.detail), headers=error.headers)


async def unexpected_error(request, error):
    return error_response(500, "internal_error", "The operation could not be completed.")
