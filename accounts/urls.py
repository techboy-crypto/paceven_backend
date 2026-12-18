from django.urls import path

from accounts.views import (
    AddressListCreateAPIView,
    AddressRetrieveUpdateDestroyAPIView,
    ChangePasswordAPIView,
    CustomerProfileRetrieveUpdateAPIView,
    ForgotPasswordAPIView,
    LoginTokenAPIView,
    LogoutAPIView,
    RegisterCreateAPIView,
    ResetPasswordAPIView,
    SetDefaultAddressAPIView,
    TokenRefreshAPIView,
    VerifyEmailAPIView,
)

app_name = "accounts"

urlpatterns = [
    path("auth/register/", RegisterCreateAPIView.as_view(), name="register"),
    path("auth/login/", LoginTokenAPIView.as_view(), name="login"),
    path("auth/token/refresh/", TokenRefreshAPIView.as_view(), name="token-refresh"),
    path("auth/logout/", LogoutAPIView.as_view(), name="logout"),
    path("auth/password/forgot/", ForgotPasswordAPIView.as_view(), name="password-forgot"),
    path("auth/password/reset/", ResetPasswordAPIView.as_view(), name="password-reset"),
    path("auth/password/change/", ChangePasswordAPIView.as_view(), name="password-change"),
    path("auth/email/verify/", VerifyEmailAPIView.as_view(), name="email-verify"),
    path("account/profile/", CustomerProfileRetrieveUpdateAPIView.as_view(), name="profile"),
    path("account/addresses/", AddressListCreateAPIView.as_view(), name="address-list-create"),
    path(
        "account/addresses/<uuid:id>/",
        AddressRetrieveUpdateDestroyAPIView.as_view(),
        name="address-detail",
    ),
    path(
        "account/addresses/<uuid:id>/set-default/",
        SetDefaultAddressAPIView.as_view(),
        name="address-set-default",
    ),
]
