"""Carts live in the database. A guest's session only holds the id of their cart."""

from django.contrib.auth.signals import user_logged_in
from django.db import transaction
from django.db.models import Sum
from django.dispatch import receiver

from .models import Cart, CartItem

MAX_PER_ITEM = 10


def get_cart(request, create=False):
    if request.user.is_authenticated:
        return Cart.objects.get_or_create(user=request.user)[0]
    cart_id = request.session.get("cart_id")
    # user=None matters: a guest session must never reach a customer's cart.
    cart = Cart.objects.filter(pk=cart_id, user=None).first() if cart_id else None
    if cart is None and create:
        cart = Cart.objects.create()
        request.session["cart_id"] = cart.pk
    return cart


def add_to_cart(cart, variant, quantity=1):
    """Returns the quantity now in the cart, limited by stock. 0 means sold out."""
    limit = min(variant.stock, MAX_PER_ITEM)
    if limit < 1:
        return 0
    with transaction.atomic():
        item, created = CartItem.objects.select_for_update().get_or_create(
            cart=cart, variant=variant, defaults={"quantity": min(quantity, limit)}
        )
        if not created:
            item.quantity = min(item.quantity + quantity, limit)
            item.save()
    return item.quantity


@receiver(user_logged_in)
def merge_guest_cart(sender, request, user, **kwargs):
    guest = Cart.objects.filter(pk=request.session.pop("cart_id", None), user=None).first()
    if guest is None:
        return
    with transaction.atomic():
        cart, _ = Cart.objects.get_or_create(user=user)
        for item in guest.lines():
            add_to_cart(cart, item.variant, item.quantity)
        guest.delete()


def cart_count(request):
    """Template context: the number shown beside the cart link."""
    if not hasattr(request, "user"):
        return {"cart_count": 0}
    if request.user.is_authenticated:
        items = CartItem.objects.filter(cart__user=request.user)
    elif request.session.get("cart_id"):
        items = CartItem.objects.filter(cart_id=request.session["cart_id"], cart__user=None)
    else:
        return {"cart_count": 0}
    return {"cart_count": items.aggregate(n=Sum("quantity"))["n"] or 0}
