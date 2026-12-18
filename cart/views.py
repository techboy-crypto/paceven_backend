from django.http import Http404
from rest_framework import status
from rest_framework.generics import (
    CreateAPIView,
    GenericAPIView,
    RetrieveAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.permissions import IsAuthenticated

from cart.models import CartItem
from cart.serializers import (
    AddCartItemSerializer,
    ApplyCouponSerializer,
    CartMergeSerializer,
    CartSerializer,
    UpdateCartItemSerializer,
)
from cart.services import (
    add_or_increment_cart_item,
    apply_coupon_to_cart,
    get_or_create_cart,
    load_cart_with_items,
    merge_guest_cart_into_user_cart,
    remove_coupon_from_cart,
    update_cart_item_quantity,
)
from core.permissions import IsCartOwnerOrGuest, parse_cart_session_header
from core.responses import APIResponse


def _cart_headers(cart):
    """Attach X-Cart-Session response header for guest carts."""
    if cart.session_token and not cart.user_id:
        return {"X-Cart-Session": str(cart.session_token)}
    return None


class CartRetrieveAPIView(RetrieveAPIView):
    """Retrieve active user or guest cart with items and totals."""

    permission_classes = [IsCartOwnerOrGuest]
    serializer_class = CartSerializer

    def get_object(self):
        cart, _ = get_or_create_cart(self.request)
        return load_cart_with_items(cart)

    def retrieve(self, request, *args, **kwargs):
        cart = self.get_object()
        serializer = self.get_serializer(cart)
        return APIResponse.success(
            data=serializer.data,
            message="Cart retrieved successfully",
            headers=_cart_headers(cart),
        )


class CartItemCreateAPIView(CreateAPIView):
    """Add product or variant to the active cart with stock validation."""

    permission_classes = [IsCartOwnerOrGuest]
    serializer_class = AddCartItemSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        cart, _ = get_or_create_cart(request)
        add_or_increment_cart_item(
            cart=cart,
            product=serializer.validated_data["product"],
            variant=serializer.validated_data["variant"],
            quantity=serializer.validated_data["quantity"],
        )
        refreshed = load_cart_with_items(cart)
        cart_data = CartSerializer(refreshed, context={"request": request}).data
        return APIResponse.success(
            data=cart_data,
            message="Item added to cart",
            status_code=status.HTTP_201_CREATED,
            headers=_cart_headers(refreshed),
        )


class CartItemDetailAPIView(RetrieveUpdateDestroyAPIView):
    """Update quantity or remove a specific item belonging to the caller's cart."""

    permission_classes = [IsCartOwnerOrGuest]
    lookup_url_kwarg = "item_id"

    def get_serializer_class(self):
        if self.request.method in ("PUT", "PATCH"):
            return UpdateCartItemSerializer
        return CartSerializer

    def get_object(self):
        cart, _ = get_or_create_cart(self.request)
        item = (
            CartItem.objects.select_related(
                "cart",
                "product__inventory",
                "variant__inventory",
            )
            .filter(pk=self.kwargs["item_id"], cart=cart)
            .first()
        )
        if not item:
            raise Http404("Cart item not found.")
        self.check_object_permissions(self.request, item)
        return item

    def retrieve(self, request, *args, **kwargs):
        item = self.get_object()
        refreshed = load_cart_with_items(item.cart)
        return APIResponse.success(
            data=CartSerializer(refreshed, context={"request": request}).data,
            message="Cart retrieved successfully",
            headers=_cart_headers(refreshed),
        )

    def update(self, request, *args, **kwargs):
        item = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        update_cart_item_quantity(
            item=item,
            quantity=serializer.validated_data["quantity"],
        )
        refreshed = load_cart_with_items(item.cart)
        return APIResponse.success(
            data=CartSerializer(refreshed, context={"request": request}).data,
            message="Cart updated successfully",
            headers=_cart_headers(refreshed),
        )

    def destroy(self, request, *args, **kwargs):
        item = self.get_object()
        cart = item.cart
        item.delete()
        refreshed = load_cart_with_items(cart)
        return APIResponse.success(
            data=CartSerializer(refreshed, context={"request": request}).data,
            message="Item removed from cart",
            headers=_cart_headers(refreshed),
        )


class CartClearAPIView(GenericAPIView):
    """Remove all line items and any attached coupon from the active cart."""

    permission_classes = [IsCartOwnerOrGuest]
    serializer_class = CartSerializer

    def delete(self, request, *args, **kwargs):
        cart, _ = get_or_create_cart(request)
        cart.items.all().delete()
        if cart.coupon_id:
            cart.coupon = None
            cart.save(update_fields=["coupon", "updated_at"])
        refreshed = load_cart_with_items(cart)
        return APIResponse.success(
            data=self.get_serializer(refreshed).data,
            message="Cart cleared successfully",
            headers=_cart_headers(refreshed),
        )


class CartApplyCouponAPIView(GenericAPIView):
    """Validate and apply a promotional coupon code to the active cart."""

    permission_classes = [IsCartOwnerOrGuest]
    serializer_class = ApplyCouponSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cart, _ = get_or_create_cart(request)
        refreshed, coupon = apply_coupon_to_cart(
            cart=cart,
            code=serializer.validated_data["code"],
        )
        return APIResponse.success(
            data=CartSerializer(refreshed, context={"request": request}).data,
            message=f"Applied {coupon.code} ({coupon.label or coupon.code})",
            headers=_cart_headers(refreshed),
        )


class CartRemoveCouponAPIView(GenericAPIView):
    """Detach an applied promotional coupon code from the active cart."""

    permission_classes = [IsCartOwnerOrGuest]
    serializer_class = CartSerializer

    def delete(self, request, *args, **kwargs):
        cart, _ = get_or_create_cart(request)
        refreshed = remove_coupon_from_cart(cart=cart)
        return APIResponse.success(
            data=self.get_serializer(refreshed).data,
            message="Coupon removed from cart",
            headers=_cart_headers(refreshed),
        )


class CartMergeAPIView(GenericAPIView):
    """Merge an anonymous X-Cart-Session cart into the authenticated customer's cart."""

    permission_classes = [IsAuthenticated]
    serializer_class = CartMergeSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session_token = (
            parse_cart_session_header(request)
            or serializer.validated_data.get("session_token")
        )
        merged_cart = merge_guest_cart_into_user_cart(
            user=request.user,
            session_token=session_token,
        )
        return APIResponse.success(
            data=CartSerializer(merged_cart, context={"request": request}).data,
            message="Cart merged successfully",
        )
