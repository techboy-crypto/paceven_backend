import logging
from django.http import JsonResponse
from rest_framework import status
from rest_framework.exceptions import (
    AuthenticationFailed,
    MethodNotAllowed,
    NotAuthenticated,
    NotFound,
    ParseError,
    PermissionDenied,
    Throttled,
    ValidationError,
)
from rest_framework.views import exception_handler

from core.responses import APIResponse

logger = logging.getLogger("core")


def _extract_detail_errors(data):
    """Normalize DRF error structures into a consistent dictionary or mapping."""
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        return {"detail": data}
    return {"detail": str(data)}


def custom_exception_handler(exc, context):
    """
    Wrap all DRF and unhandled server exceptions in the standard APIResponse envelope.
    """
    response = exception_handler(exc, context)

    if response is None:
        logger.exception("Unhandled exception in API view", exc_info=exc)
        return APIResponse.error(
            message="An unexpected internal error occurred.",
            errors={"detail": "Internal server error"},
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    errors = _extract_detail_errors(response.data)

    if isinstance(exc, (ValidationError, ParseError)):
        message = "Validation failed"
    elif isinstance(exc, (NotAuthenticated, AuthenticationFailed)) or response.status_code == 401:
        message = "Authentication credentials were not provided or are invalid."
    elif isinstance(exc, PermissionDenied) or response.status_code == 403:
        message = "You do not have permission to perform this action."
    elif isinstance(exc, NotFound) or response.status_code == 404:
        message = "Resource not found."
    elif isinstance(exc, MethodNotAllowed):
        message = "HTTP method not allowed."
    elif isinstance(exc, Throttled):
        message = "Request was throttled. Please try again later."
    else:
        detail = errors.get("detail") if isinstance(errors, dict) else None
        message = str(detail) if detail else "Request could not be processed."

    return APIResponse.error(
        message=message,
        errors=errors,
        status_code=response.status_code,
        headers=response.headers,
    )


def custom_404_handler(request, exception=None):
    """Fallback JSON 404 handler for unmatched non-DRF routes when DEBUG=False."""
    return JsonResponse(
        {
            "success": False,
            "message": "Resource not found.",
            "data": None,
            "errors": {"detail": "Not found"},
        },
        status=status.HTTP_404_NOT_FOUND,
    )


def custom_500_handler(request):
    """Fallback JSON 500 handler when DEBUG=False."""
    return JsonResponse(
        {
            "success": False,
            "message": "An unexpected internal error occurred.",
            "data": None,
            "errors": {"detail": "Internal server error"},
        },
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
