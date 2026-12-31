import secrets

from django.db import transaction

from .models import Cart, Order, OrderItem, Variant


class CheckoutError(Exception):
    """The message is shown to the customer."""


def process_payment(amount):
    """Pretend payment that always succeeds. Swap this out to use a real provider."""
    return f"FAKE-{secrets.token_hex(4).upper()}"


@transaction.atomic
def place_order(user, checkout_id, shipping, expected_total):
    # Locking the cart makes simultaneous submissions from one user take turns.
    cart = Cart.objects.select_for_update().get_or_create(user=user)[0]

    # A double-click or refresh gets the original order back.
    existing = Order.objects.filter(user=user, checkout_id=checkout_id).first()
    if existing:
        return existing

    items = list(cart.lines())
    if not items:
        raise CheckoutError("Your cart is empty.")

    # Lock the stock rows, always in the same order so two checkouts can't deadlock.
    # Prices and stock are read from these rows, never from the browser.
    variants = {
        v.pk: v
        for v in Variant.objects.select_for_update()
        .filter(pk__in=[i.variant_id for i in items])
        .order_by("pk")
    }
    for item in items:
        available = variants[item.variant_id].stock
        if available < item.quantity:
            title = item.variant.album.title
            raise CheckoutError(
                f"{title} just sold out. Remove it to continue."
                if available == 0
                else f"Only {available} left of {title}. Lower the quantity to continue."
            )

    total = sum(variants[i.variant_id].price * i.quantity for i in items)
    if total != expected_total:
        raise CheckoutError("Your cart changed since you last saw it. Check it and try again.")

    order = Order.objects.create(
        user=user,
        checkout_id=checkout_id,
        payment_ref=process_payment(total),
        total=total,
        **shipping,
    )
    for item in items:
        variant = variants[item.variant_id]
        OrderItem.objects.create(
            order=order,
            variant=variant,
            description=str(item.variant),
            unit_price=variant.price,
            quantity=item.quantity,
        )
        variant.stock -= item.quantity
        variant.save(update_fields=["stock"])
    cart.items.all().delete()
    return order
