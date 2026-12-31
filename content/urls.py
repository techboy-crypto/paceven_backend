from django.urls import include, path
from rest_framework.routers import DefaultRouter

from content.views import (
    AdminBlogCategoryViewSet,
    AdminBlogPostViewSet,
    AdminCallbackListAPIView,
    AdminCallbackUpdateAPIView,
    AdminInquiryListAPIView,
    AdminInquiryUpdateAPIView,
    BlogCategoryListAPIView,
    BlogPostListAPIView,
    BlogPostRetrieveAPIView,
    CallbackCreateAPIView,
    ContactCreateAPIView,
    StoreContactInfoRetrieveAPIView,
    StoreInfoRetrieveAPIView,
)

app_name = "content"

admin_router = DefaultRouter()
admin_router.register("admin/blog", AdminBlogPostViewSet, basename="admin-blog")
admin_router.register("admin/blog-categories", AdminBlogCategoryViewSet, basename="admin-blog-category")

urlpatterns = [
    path("blog/categories/", BlogCategoryListAPIView.as_view(), name="blog-categories"),
    path("blog/posts/", BlogPostListAPIView.as_view(), name="blog-post-list"),
    path("blog/posts/<slug:slug>/", BlogPostRetrieveAPIView.as_view(), name="blog-post-detail"),
    path("contact/", ContactCreateAPIView.as_view(), name="contact-create"),
    path("contact-info/", StoreContactInfoRetrieveAPIView.as_view(), name="contact-info"),
    path("callbacks/", CallbackCreateAPIView.as_view(), name="callback-create"),
    path("store/info/", StoreInfoRetrieveAPIView.as_view(), name="store-info"),
    path("admin/inquiries/", AdminInquiryListAPIView.as_view(), name="admin-inquiry-list"),
    path(
        "admin/inquiries/<uuid:id>/",
        AdminInquiryUpdateAPIView.as_view(),
        name="admin-inquiry-update",
    ),
    path("admin/callbacks/", AdminCallbackListAPIView.as_view(), name="admin-callback-list"),
    path(
        "admin/callbacks/<uuid:id>/",
        AdminCallbackUpdateAPIView.as_view(),
        name="admin-callback-update",
    ),
    path("", include(admin_router.urls)),
]