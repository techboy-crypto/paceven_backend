from rest_framework import status
from rest_framework.generics import (
    CreateAPIView,
    GenericAPIView,
    ListCreateAPIView,
    RetrieveUpdateAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.permissions import AllowAny, IsAuthenticated

from accounts.models import CustomerProfile, ShippingAddress
from accounts.serializers import (
    ChangePasswordSerializer,
    CustomerProfileUpdateSerializer,
    ForgotPasswordSerializer,
    LoginSerializer,
    LogoutSerializer,
    RegisterSerializer,
    ResetPasswordSerializer,
    ShippingAddressSerializer,
    TokenRefreshPayloadSerializer,
    UserProfileSerializer,
    VerifyEmailSerializer,
)
from accounts.services import delete_shipping_address, set_default_shipping_address
from accounts.tokens import get_tokens_for_user
from core.permissions import IsOwner
from core.responses import APIResponse


class RegisterCreateAPIView(CreateAPIView):
    """Register a new customer account and return JWT credentials."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = RegisterSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        user_data = UserProfileSerializer(user, context={"request": request}).data
        tokens = get_tokens_for_user(user)
        return APIResponse.success(
            data={"user": user_data, "tokens": tokens},
            message="Account created successfully",
            status_code=status.HTTP_201_CREATED,
        )


class LoginTokenAPIView(GenericAPIView):
    """Authenticate customer by email and password and issue JWT tokens."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = LoginSerializer

    def get_authenticate_header(self, request):
        return 'Bearer realm="api"'

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        CustomerProfile.objects.get_or_create(user=user)
        user_data = UserProfileSerializer(user, context={"request": request}).data
        tokens = get_tokens_for_user(user)
        return APIResponse.success(
            data={"user": user_data, "tokens": tokens},
            message="Login successful",
        )


class TokenRefreshAPIView(GenericAPIView):
    """Rotate refresh token and issue a new JWT access/refresh pair."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = TokenRefreshPayloadSerializer

    def get_authenticate_header(self, request):
        return 'Bearer realm="api"'

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return APIResponse.success(
            data=serializer.validated_data,
            message="Token refreshed successfully",
        )


class LogoutAPIView(GenericAPIView):
    """Invalidate the provided refresh token by adding it to the blacklist."""

    permission_classes = [IsAuthenticated]
    serializer_class = LogoutSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return APIResponse.success(
            data=None,
            message="Logged out successfully",
        )


class ForgotPasswordAPIView(GenericAPIView):
    """Trigger password reset email without leaking account existence."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ForgotPasswordSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return APIResponse.success(
            data=None,
            message="If an account matches that email, password reset instructions have been sent.",
        )


class ResetPasswordAPIView(GenericAPIView):
    """Confirm password reset token and update customer password."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ResetPasswordSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return APIResponse.success(
            data=None,
            message="Password has been reset successfully.",
        )


class VerifyEmailAPIView(GenericAPIView):
    """Activate customer email verification status using UID and token."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = VerifyEmailSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return APIResponse.success(
            data=UserProfileSerializer(user, context={"request": request}).data,
            message="Email verified successfully.",
        )


class ChangePasswordAPIView(GenericAPIView):
    """Update authenticated customer password after verifying current password."""

    permission_classes = [IsAuthenticated]
    serializer_class = ChangePasswordSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return APIResponse.success(
            data=None,
            message="Password updated successfully.",
        )


class CustomerProfileRetrieveUpdateAPIView(RetrieveUpdateAPIView):
    """Retrieve or partially update the authenticated customer's profile."""

    permission_classes = [IsAuthenticated]

    def get_object(self):
        CustomerProfile.objects.get_or_create(user=self.request.user)
        return self.request.user

    def get_serializer_class(self):
        if self.request.method in ("PUT", "PATCH"):
            return CustomerProfileUpdateSerializer
        return UserProfileSerializer

    def retrieve(self, request, *args, **kwargs):
        user = self.get_object()
        data = UserProfileSerializer(user, context={"request": request}).data
        return APIResponse.success(
            data=data,
            message="Profile retrieved successfully",
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        data = UserProfileSerializer(user, context={"request": request}).data
        return APIResponse.success(
            data=data,
            message="Profile updated successfully",
        )


class AddressListCreateAPIView(ListCreateAPIView):
    """List authenticated customer's addresses or add a new shipping address."""

    permission_classes = [IsAuthenticated]
    serializer_class = ShippingAddressSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ShippingAddress.objects.none()
        return ShippingAddress.objects.filter(user=self.request.user).order_by(
            "-is_default", "-created_at"
        )

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Addresses retrieved successfully",
        )

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        address = serializer.save()
        return APIResponse.success(
            data=self.get_serializer(address).data,
            message="Address created successfully",
            status_code=status.HTTP_201_CREATED,
        )


class AddressRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    """Retrieve, update, or delete an individual customer-owned shipping address."""

    permission_classes = [IsAuthenticated, IsOwner]
    serializer_class = ShippingAddressSerializer
    lookup_url_kwarg = "id"

    def get_queryset(self):
        return ShippingAddress.objects.all()

    def retrieve(self, request, *args, **kwargs):
        address = self.get_object()
        return APIResponse.success(
            data=self.get_serializer(address).data,
            message="Address retrieved successfully",
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        address = serializer.save()
        return APIResponse.success(
            data=self.get_serializer(address).data,
            message="Address updated successfully",
        )

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        delete_shipping_address(address=instance)
        return APIResponse.success(
            data=None,
            message="Address deleted successfully",
        )


class SetDefaultAddressAPIView(GenericAPIView):
    """Atomically mark a specific customer-owned address as the default address."""

    permission_classes = [IsAuthenticated, IsOwner]
    serializer_class = ShippingAddressSerializer
    lookup_url_kwarg = "id"

    def get_queryset(self):
        return ShippingAddress.objects.all()

    def post(self, request, *args, **kwargs):
        address = self.get_object()
        updated = set_default_shipping_address(address=address)
        return APIResponse.success(
            data=self.get_serializer(updated).data,
            message="Default address updated successfully",
        )
