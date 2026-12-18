from rest_framework.pagination import PageNumberPagination
from core.responses import APIResponse


class StandardPagination(PageNumberPagination):
    """Standardized pagination returning items and pagination metadata in APIResponse."""

    page_size = 12
    page_size_query_param = "page_size"
    max_page_size = 100
    message = "Data retrieved successfully"

    def get_paginated_response(self, data):
        return APIResponse.success(
            data={
                "items": data,
                "pagination": {
                    "count": self.page.paginator.count,
                    "page": self.page.number,
                    "page_size": self.get_page_size(self.request),
                    "total_pages": self.page.paginator.num_pages,
                    "next": self.get_next_link(),
                    "previous": self.get_previous_link(),
                },
            },
            message=self.message,
        )

    def get_paginated_response_schema(self, schema):
        return {
            "type": "object",
            "properties": {
                "success": {"type": "boolean", "example": True},
                "message": {"type": "string", "example": "Data retrieved successfully"},
                "data": {
                    "type": "object",
                    "properties": {
                        "items": schema,
                        "pagination": {
                            "type": "object",
                            "properties": {
                                "count": {"type": "integer", "example": 39},
                                "page": {"type": "integer", "example": 1},
                                "page_size": {"type": "integer", "example": 12},
                                "total_pages": {"type": "integer", "example": 4},
                                "next": {"type": "string", "nullable": True},
                                "previous": {"type": "string", "nullable": True},
                            },
                        },
                    },
                },
                "errors": {"type": "object", "nullable": True, "example": None},
            },
        }
