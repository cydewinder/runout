import threading
import uuid
from decimal import Decimal

from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse

from .checkout import CheckoutError, place_order
from .models import Album, Artist, Cart, CartItem, Order, User, Variant

PASSWORD = "correct-horse-battery"
SHIPPING = {
    "ship_name": "Ada Example",
    "ship_line1": "1 Demo Street",
    "ship_line2": "",
    "ship_city": "Springfield",
    "ship_region": "NY",
    "ship_postcode": "10001",
}


def make_variant(stock=5, price="20.00", sku="T-1"):
    artist, _ = Artist.objects.get_or_create(name="Test Artist")
    album = Album.objects.create(
        artist=artist, title=f"Album {sku}", slug=sku.lower(), year=1970, genre="Rock"
    )
    return Variant.objects.create(
        album=album, sku=sku, name="Black vinyl", price=Decimal(price), stock=stock
    )


class StoreTests(TestCase):
    def setUp(self):
        self.variant = make_variant()
        self.user = User.objects.create_user("ada@example.com", PASSWORD)

    def log_in(self, email="ada@example.com", password=PASSWORD):
        return self.client.post(reverse("login"), {"username": email, "password": password})

    def add(self, variant=None):
        return self.client.post(reverse("cart_add", args=[(variant or self.variant).pk]))

    def start_checkout(self):
        self.client.post(reverse("checkout_shipping"), SHIPPING)
        page = self.client.get(reverse("checkout_payment"))
        return page, page.context["form"].initial["checkout_id"]

    def test_pages_render(self):
        for url in [
            reverse("home"),
            reverse("home") + "?q=album",
            reverse("home") + "?q=%00",
            reverse("home") + "?genre=Rock",
            self.variant.album.get_absolute_url(),
            reverse("cart"),
            reverse("login"),
            reverse("register"),
        ]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_register_logs_in_and_keeps_guest_cart(self):
        self.add()
        self.client.post(
            reverse("register"),
            {"email": "New@Example.com", "password1": PASSWORD, "password2": PASSWORD},
        )
        user = User.objects.get(email="new@example.com")
        self.assertEqual(user.cart.items.get().quantity, 1)

    def test_guest_cart_merges_and_survives_logout(self):
        CartItem.objects.create(
            cart=Cart.objects.create(user=self.user), variant=self.variant, quantity=2
        )
        self.add()
        self.log_in("ADA@example.com")
        self.assertEqual(self.user.cart.items.get().quantity, 3)
        self.client.post(reverse("logout"))
        self.assertEqual(self.client.get(reverse("cart")).context["total"], 0)
        self.log_in()
        self.assertEqual(self.client.get(reverse("cart")).context["total"], Decimal("60.00"))

    def test_quantity_is_limited_by_stock(self):
        for _ in range(8):
            self.add()
        self.assertEqual(CartItem.objects.get().quantity, 5)

    def test_checkout(self):
        self.log_in()
        self.add()
        page, checkout_id = self.start_checkout()
        for field in ["card-name", "card-number", "card-expiry", "card-cvc"]:
            tag = page.content.decode().split(f'<input id="{field}"')[1].split(">")[0]
            self.assertNotIn("name=", tag)

        data = {"checkout_id": checkout_id}
        first = self.client.post(reverse("checkout_payment"), data)
        second = self.client.post(reverse("checkout_payment"), data)
        order = Order.objects.get()
        self.assertRedirects(first, order.get_absolute_url())
        self.assertEqual(first.url, second.url)
        self.assertEqual((order.total, order.status), (Decimal("20.00"), "paid"))
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 4)
        self.assertFalse(self.user.cart.items.exists())
        self.assertEqual(self.client.get(reverse("orders")).status_code, 200)

    def test_price_change_during_checkout_is_not_charged(self):
        self.log_in()
        self.add()
        _, checkout_id = self.start_checkout()
        Variant.objects.update(price=Decimal("99.00"))
        response = self.client.post(reverse("checkout_payment"), {"checkout_id": checkout_id})
        self.assertRedirects(response, reverse("cart"))
        self.assertFalse(Order.objects.exists())

    def test_cannot_reach_another_users_data(self):
        self.log_in()
        self.add()
        _, checkout_id = self.start_checkout()
        self.client.post(reverse("checkout_payment"), {"checkout_id": checkout_id})
        self.add()
        item = CartItem.objects.get()
        order = Order.objects.get()

        User.objects.create_user("eve@example.com", PASSWORD)
        self.client.post(reverse("logout"))
        update = reverse("cart_update", args=[item.pk])
        self.assertEqual(self.client.post(update, {"quantity": 0}).status_code, 404)
        self.log_in("eve@example.com")
        self.assertEqual(self.client.get(order.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.post(update, {"quantity": 0}).status_code, 404)
        self.assertTrue(CartItem.objects.filter(pk=item.pk).exists())

    def test_wishlist(self):
        toggle = reverse("wishlist_toggle", args=[self.variant.pk])
        self.assertIn(reverse("login"), self.client.post(toggle).url)
        self.log_in()
        self.client.post(toggle)
        self.assertContains(self.client.get(reverse("wishlist")), "Album T-1")
        self.client.post(toggle)
        self.assertFalse(self.user.wishlist.exists())

    def test_login_is_throttled(self):
        for _ in range(5):
            self.log_in(password="wrong")
        self.assertEqual(self.log_in().status_code, 200)  # right password, still blocked
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_no_open_redirect(self):
        response = self.client.post(
            reverse("cart_add", args=[self.variant.pk]), {"next": "https://evil.example/"}
        )
        self.assertEqual(response.url, reverse("cart"))

    def test_csrf_is_enforced(self):
        client = Client(enforce_csrf_checks=True)
        url = reverse("cart_add", args=[self.variant.pk])
        self.assertEqual(client.post(url).status_code, 403)

    def test_admin_pages(self):
        User.objects.create_superuser("root@example.com", PASSWORD)
        self.log_in("root@example.com")
        for name in ["user", "album", "order", "artist"]:
            url = reverse(f"admin:store_{name}_changelist")
            self.assertEqual(self.client.get(url).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("admin:store_user_add")).status_code, 200)


class ConcurrencyTests(TransactionTestCase):
    """Needs row locks, so this is skipped on SQLite."""

    def race(self, *calls):
        results, barrier = [], threading.Barrier(len(calls))

        def run(args):
            barrier.wait()
            try:
                results.append(place_order(*args))
            except CheckoutError as error:
                results.append(error)
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=(c,)) for c in calls]
        [t.start() for t in threads]
        [t.join() for t in threads]
        return results

    def customer(self, email, variant):
        user = User.objects.create_user(email, PASSWORD)
        CartItem.objects.create(cart=Cart.objects.create(user=user), variant=variant)
        return user

    @skipUnlessDBFeature("has_select_for_update")
    def test_last_copy_sells_once(self):
        variant = make_variant(stock=1)
        users = [self.customer(f"u{i}@example.com", variant) for i in range(5)]
        self.race(*[(u, uuid.uuid4(), SHIPPING, Decimal("20.00")) for u in users])
        variant.refresh_from_db()
        self.assertEqual((Order.objects.count(), variant.stock), (1, 0))

    @skipUnlessDBFeature("has_select_for_update")
    def test_double_submit_orders_once(self):
        user = self.customer("ada@example.com", make_variant())
        call = (user, uuid.uuid4(), SHIPPING, Decimal("20.00"))
        results = self.race(call, call, call)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(len({r.pk for r in results}), 1)
