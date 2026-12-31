from django.db.models import Q
from rest_framework import filters, status, viewsets
from rest_framework.generics import CreateAPIView, ListAPIView, RetrieveAPIView, UpdateAPIView
from rest_framework.permissions import AllowAny, IsAdminUser

from content.models import BlogCategory, BlogPost, CallbackRequest, ContactInquiry
from content.serializers import (
    AdminBlogCategorySerializer,
    AdminBlogPostSerializer,
    AdminCallbackRequestStatusSerializer,
    AdminContactInquiryStatusSerializer,
    BlogCategorySerializer,
    BlogPostDetailSerializer,
    BlogPostSummarySerializer,
    CallbackRequestSerializer,
    ContactInquirySerializer,
    StoreContactInfoSerializer,
    StoreInfoSerializer,
)
from content.services import get_latest_contact_info, get_store_info_payload
from core.mixins import APIResponseModelViewSetMixin
from core.pagination import StandardPagination
from core.responses import APIResponse


class BlogPagination(StandardPagination):
    """Pagination supporting both ?page_size= and ?limit= query parameters."""

    def get_page_size(self, request):
        raw_limit = request.query_params.get("limit")
        if raw_limit is not None:
            try:
                parsed = int(raw_limit)
                if 1 <= parsed <= self.max_page_size:
                    return parsed
            except (TypeError, ValueError):
                pass
        return super().get_page_size(request)


class BlogCategoryListAPIView(ListAPIView):
    """List active editorial blog categories."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = BlogCategorySerializer
    pagination_class = None

    def get_queryset(self):
        return BlogCategory.objects.filter(is_active=True).order_by("sort_order", "name")

    def list(self, request, *args, **kwargs):
        serializer = self.get_serializer(self.get_queryset(), many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Blog categories retrieved successfully",
        )


class BlogPostListAPIView(ListAPIView):
    """List published blog articles with optional category, featured, and search filters."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = BlogPostSummarySerializer
    pagination_class = BlogPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["title", "short_title", "excerpt", "author_name"]

    def get_queryset(self):
        qs = (
            BlogPost.objects.select_related("category")
            .filter(is_published=True, category__is_active=True)
            .order_by("-is_featured", "-published_at", "-created_at")
        )
        category_param = (self.request.query_params.get("category") or "").strip()
        if category_param and category_param.lower() not in ("all", "all-articles", "all articles"):
            qs = qs.filter(
                Q(category__slug__iexact=category_param)
                | Q(category__name__iexact=category_param)
            )
        featured_param = (self.request.query_params.get("featured") or "").strip().lower()
        if featured_param in ("true", "1", "yes"):
            qs = qs.filter(is_featured=True)
        elif featured_param in ("false", "0", "no"):
            qs = qs.filter(is_featured=False)
        return qs


class BlogPostRetrieveAPIView(RetrieveAPIView):
    """Retrieve full structured blog article and related articles by slug."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = BlogPostDetailSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return BlogPost.objects.select_related("category").filter(
            is_published=True,
            category__is_active=True,
        )

    def retrieve(self, request, *args, **kwargs):
        post = self.get_object()
        return APIResponse.success(
            data=self.get_serializer(post).data,
            message="Blog post retrieved successfully",
        )


class ContactCreateAPIView(CreateAPIView):
    """Persist public Contact Us inquiries and trigger notification logs."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ContactInquirySerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        inquiry = serializer.save()
        return APIResponse.success(
            data=ContactInquirySerializer(inquiry).data,
            message="Your message has been received. Our team will contact you shortly.",
            status_code=status.HTTP_201_CREATED,
        )


class CallbackCreateAPIView(CreateAPIView):
    """Persist public Request Callback leads and trigger notification logs."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = CallbackRequestSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        callback = serializer.save()
        return APIResponse.success(
            data=CallbackRequestSerializer(callback).data,
            message="Callback request scheduled. Our specialists will reach out shortly.",
            status_code=status.HTTP_201_CREATED,
        )


NO_STORE_CACHE_HEADERS = {
    "Cache-Control": "no-cache, no-store, must-revalidate",
}


class StoreContactInfoRetrieveAPIView(RetrieveAPIView):
    """Retrieve the latest dynamic storefront contact info from the database."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = StoreContactInfoSerializer

    def get_object(self):
        return get_latest_contact_info()

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance is None:
            return APIResponse.success(
                data=None,
                message="Contact information is not configured",
                headers=NO_STORE_CACHE_HEADERS,
            )
        serializer = self.get_serializer(instance)
        return APIResponse.success(
            data=serializer.data,
            message="Contact information retrieved successfully",
            headers=NO_STORE_CACHE_HEADERS,
        )


class StoreInfoRetrieveAPIView(RetrieveAPIView):
    """Return store location, business hours, contacts, and policy info."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = StoreInfoSerializer

    def get_object(self):
        return get_store_info_payload()

    def retrieve(self, request, *args, **kwargs):
        serializer = self.get_serializer(self.get_object())
        return APIResponse.success(
            data=serializer.data,
            message="Store information retrieved successfully",
            headers=NO_STORE_CACHE_HEADERS,
        )


class AdminBlogCategoryViewSet(APIResponseModelViewSetMixin, viewsets.ModelViewSet):
    """Staff-only CRUD ViewSet for BlogCategory."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminBlogCategorySerializer
    pagination_class = StandardPagination
    resource_name = "Blog category"
    queryset = BlogCategory.objects.all().order_by("sort_order", "name")


class AdminBlogPostViewSet(APIResponseModelViewSetMixin, viewsets.ModelViewSet):
    """Staff-only CRUD ViewSet for authoring and publishing BlogPost entries."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminBlogPostSerializer
    pagination_class = StandardPagination
    resource_name = "Blog post"
    filter_backends = [filters.SearchFilter]
    search_fields = ["title", "short_title", "excerpt", "author_name"]
    queryset = BlogPost.objects.select_related("category", "author").order_by(
        "-is_featured", "-published_at", "-created_at"
    )


class AdminInquiryListAPIView(ListAPIView):
    """Staff-only list of Contact Us inquiries with status filter."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminContactInquiryStatusSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = ContactInquiry.objects.all().order_by("-created_at")
        status_param = (self.request.query_params.get("status") or "").strip().lower()
        if status_param in ContactInquiry.Status.values:
            qs = qs.filter(status=status_param)
        return qs


class AdminInquiryUpdateAPIView(UpdateAPIView):
    """Staff-only endpoint to mark ContactInquiry new/resolved."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminContactInquiryStatusSerializer
    lookup_field = "pk"
    lookup_url_kwarg = "id"
    http_method_names = ["patch", "head", "options"]
    queryset = ContactInquiry.objects.all()

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", True)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        return APIResponse.success(
            data=self.get_serializer(updated).data,
            message="Inquiry status updated successfully",
        )


class AdminCallbackListAPIView(ListAPIView):
    """Staff-only list of customer CallbackRequest leads."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminCallbackRequestStatusSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = CallbackRequest.objects.all().order_by("-created_at")
        status_param = (self.request.query_params.get("status") or "").strip().lower()
        if status_param in CallbackRequest.Status.values:
            qs = qs.filter(status=status_param)
        return qs


class AdminCallbackUpdateAPIView(UpdateAPIView):
    """Staff-only endpoint to mark CallbackRequest new/called."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminCallbackRequestStatusSerializer
    lookup_field = "pk"
    lookup_url_kwarg = "id"
    http_method_names = ["patch", "head", "options"]
    queryset = CallbackRequest.objects.all()

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", True)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        return APIResponse.success(
            data=self.get_serializer(updated).data,
            message="Callback request status updated successfully",
        )