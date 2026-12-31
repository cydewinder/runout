import uuid
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db.models import Min, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .cart import add_to_cart, get_cart
from .checkout import CheckoutError, place_order
from .forms import PaymentForm, QuantityForm, RegisterForm, SearchForm, ShippingForm
from .models import Album, CartItem, Order, Variant, WishlistItem


def _safe_next(request, default):
    """Follow ?next= only when it stays on this site (prevents open redirects)."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return default


# --- Catalog ----------------------------------------------------------------


def home(request):
    catalog = Album.objects.select_related("artist").annotate(
        from_price=Min("variants__price"), in_stock=Sum("variants__stock")
    )
    form = SearchForm(request.GET)
    query = genre = ""
    if form.is_valid():
        query, genre = form.cleaned_data["q"], form.cleaned_data["genre"]
    albums = catalog
    if query:
        albums = albums.filter(Q(title__icontains=query) | Q(artist__name__icontains=query))
    if genre:
        albums = albums.filter(genre=genre)
    return render(
        request,
        "store/home.html",
        {
            "shelf": None if query or genre else catalog.order_by("palette", "pk"),
            "albums": albums,
            "genres": Album.objects.order_by("genre").values_list("genre", flat=True).distinct(),
            "query": query,
            "genre": genre,
        },
    )


def album(request, slug):
    record = get_object_or_404(Album.objects.select_related("artist"), slug=slug)
    saved = set()
    if request.user.is_authenticated:
        saved = set(
            request.user.wishlist.filter(variant__album=record).values_list(
                "variant_id", flat=True
            )
        )
    return render(request, "store/album.html", {"album": record, "saved": saved})


# --- Accounts ---------------------------------------------------------------


def register(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        return redirect(_safe_next(request, "home"))
    return render(
        request, "store/register.html", {"form": form, "next": _safe_next(request, "")}
    )


# --- Cart -------------------------------------------------------------------


def cart(request):
    current = get_cart(request)
    return render(
        request,
        "store/cart.html",
        {
            "lines": current.lines() if current else [],
            "total": current.total() if current else 0,
        },
    )


@require_POST
def cart_add(request, variant_id):
    variant = get_object_or_404(Variant.objects.select_related("album"), pk=variant_id)
    if add_to_cart(get_cart(request, create=True), variant):
        messages.success(request, f"Added {variant.album.title} to your cart.")
    else:
        messages.error(request, f"{variant.album.title} is sold out in that version.")
    return redirect(_safe_next(request, "cart"))


@require_POST
def cart_update(request, item_id):
    # Filtering by the visitor's own cart is what stops them editing someone else's.
    item = get_object_or_404(
        CartItem.objects.select_related("variant__album"), pk=item_id, cart=get_cart(request)
    )
    form = QuantityForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a quantity from 0 to 10.")
        return redirect("cart")
    quantity = min(form.cleaned_data["quantity"], item.variant.stock)
    if quantity < form.cleaned_data["quantity"]:
        messages.error(request, f"Only {quantity} left of {item.variant.album.title}.")
    if quantity == 0:
        item.delete()
    else:
        item.quantity = quantity
        item.save()
    return redirect("cart")


# --- Wishlist ---------------------------------------------------------------


@login_required
def wishlist(request):
    items = request.user.wishlist.select_related("variant__album__artist")
    return render(request, "store/wishlist.html", {"items": items})


@login_required
@require_POST
def wishlist_toggle(request, variant_id):
    variant = get_object_or_404(Variant.objects.select_related("album"), pk=variant_id)
    item, created = WishlistItem.objects.get_or_create(user=request.user, variant=variant)
    if not created:
        item.delete()
    verb = "Saved" if created else "Removed"
    where = "to" if created else "from"
    messages.success(request, f"{verb} {variant.album.title} {where} your wishlist.")
    return redirect(_safe_next(request, "wishlist"))


# --- Checkout and orders ----------------------------------------------------


@login_required
def checkout_shipping(request):
    if not get_cart(request).items.exists():
        return redirect("cart")
    initial = request.session.get("shipping")
    if initial is None:
        last = request.user.orders.first()
        initial = {f: getattr(last, f) for f in ShippingForm.Meta.fields} if last else {}
    form = ShippingForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        request.session["shipping"] = form.cleaned_data
        return redirect("checkout_payment")
    return render(request, "store/shipping.html", {"form": form})


@login_required
def checkout_payment(request):
    if request.method == "POST":
        form = PaymentForm(request.POST)
        if not form.is_valid():
            return redirect("checkout_payment")
        checkout_id = form.cleaned_data["checkout_id"]
        done = Order.objects.filter(user=request.user, checkout_id=checkout_id).first()
        if done:
            return redirect(done)
        shipping = request.session.get("shipping")
        if not shipping:
            return redirect("checkout_shipping")
        try:
            order = place_order(
                request.user,
                checkout_id,
                shipping,
                Decimal(request.session.get("quoted_total", "-1")),
            )
        except CheckoutError as error:
            messages.error(request, str(error))
            return redirect("cart")
        request.session.pop("shipping", None)
        request.session.pop("quoted_total", None)
        return redirect(order)

    current = get_cart(request)
    lines = list(current.lines())
    if not lines:
        return redirect("cart")
    if not request.session.get("shipping"):
        return redirect("checkout_shipping")
    total = sum(line.line_total for line in lines)
    # Remember the price we showed, so we never charge a different one.
    request.session["quoted_total"] = str(total)
    return render(
        request,
        "store/payment.html",
        {
            "form": PaymentForm(initial={"checkout_id": uuid.uuid4()}),
            "lines": lines,
            "total": total,
            "shipping": request.session["shipping"],
        },
    )


@login_required
def orders(request):
    return render(request, "store/orders.html", {"orders": request.user.orders.all()})


@login_required
def order(request, number):
    # user=request.user is the access control check. Without it, anyone who
    # learned an order number could read someone else's address.
    record = get_object_or_404(Order, number=number, user=request.user)
    return render(request, "store/order.html", {"order": record})
