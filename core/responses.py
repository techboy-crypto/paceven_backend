from rest_framework import status
from rest_framework.response import Response


class APIResponse:
    """Standardized JSON response envelope helper across all API endpoints."""

    @staticmethod
    def success(
        data=None,
        message="Success",
        status_code=status.HTTP_200_OK,
        headers=None,
    ):
        payload = {
            "success": True,
            "message": message,
            "data": data,
            "errors": None,
        }
        return Response(payload, status=status_code, headers=headers)

    @staticmethod
    def error(
        message="Something went wrong",
        errors=None,
        status_code=status.HTTP_400_BAD_REQUEST,
        data=None,
        headers=None,
    ):
        payload = {
            "success": False,
            "message": message,
            "data": data,
            "errors": errors,
        }
        return Response(payload, status=status_code, headers=headers)
