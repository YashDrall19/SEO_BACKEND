"""Consistent DRF exception handling and domain exceptions."""

from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.views import exception_handler


class ConflictError(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The request conflicts with the current state of the resource."
    default_code = "conflict"


class ProviderUnavailableError(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "External provider is currently unavailable."
    default_code = "provider_unavailable"


class ProviderDisabledError(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "External provider adapter is disabled."
    default_code = "provider_disabled"


class InsufficientCreditsError(APIException):
    status_code = status.HTTP_402_PAYMENT_REQUIRED
    default_detail = "Insufficient credits to perform this operation."
    default_code = "insufficient_credits"


def custom_exception_handler(exc, context):
    """Wrap DRF error responses in a predictable envelope without leaking internals."""
    response = exception_handler(exc, context)
    if response is None:
        return None

    code = getattr(exc, "default_code", "error")
    if hasattr(exc, "get_codes"):
        codes = exc.get_codes()
        if isinstance(codes, str):
            code = codes

    message = "Request failed."
    if isinstance(response.data, dict) and "detail" in response.data:
        message = str(response.data["detail"])
    elif isinstance(response.data, list) and response.data:
        message = str(response.data[0])

    response.data = {
        "error": {
            "code": code,
            "message": message,
            "details": response.data,
        }
    }
    return response
