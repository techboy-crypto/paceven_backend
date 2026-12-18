from rest_framework import status

from core.responses import APIResponse


class APIResponseModelViewSetMixin:
    """Wrap standard ModelViewSet responses inside the unified APIResponse envelope."""

    resource_name = "Resource"

    def _is_enveloped(self, data):
        return isinstance(data, dict) and {"success", "message", "data", "errors"}.issubset(data.keys())

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        if self._is_enveloped(response.data):
            return response
        return APIResponse.success(
            data=response.data,
            message=f"{self.resource_name} list retrieved successfully",
            status_code=response.status_code,
        )

    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        return APIResponse.success(
            data=response.data,
            message=f"{self.resource_name} retrieved successfully",
            status_code=response.status_code,
        )

    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)
        return APIResponse.success(
            data=response.data,
            message=f"{self.resource_name} created successfully",
            status_code=status.HTTP_201_CREATED,
            headers=dict(response.headers) if response.headers else None,
        )

    def update(self, request, *args, **kwargs):
        response = super().update(request, *args, **kwargs)
        return APIResponse.success(
            data=response.data,
            message=f"{self.resource_name} updated successfully",
            status_code=response.status_code,
        )

    def destroy(self, request, *args, **kwargs):
        super().destroy(request, *args, **kwargs)
        return APIResponse.success(
            data=None,
            message=f"{self.resource_name} deleted successfully",
            status_code=status.HTTP_200_OK,
        )