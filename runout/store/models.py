import uuid

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=email.strip().lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        return self.create_user(
            email, password, **{**extra, "is_staff": True, "is_superuser": True}
        )

    def get_by_natural_key(self, email):
        return self.get(email=email.strip().lower())


class User(AbstractUser):
    """Users log in with an email address instead of a username."""

    username = None
    email = models.EmailField(unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    def clean(self):
        super().clean()
        self.email = self.email.strip().lower()


class FailedLogin(models.Model):
    email = models.CharField(max_length=254)
    ip = models.GenericIPAddressField()
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["email", "ip", "at"])]


class Artist(models.Model):
    name = models.CharField(max_length=200, unique=True)

    def __str__(self):
        return self.name


class Album(models.Model):
    artist = models.ForeignKey(Artist, on_delete=models.PROTECT, related_name="albums")
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True)
    year = models.PositiveSmallIntegerField()
    genre = models.CharField(max_length=50, db_index=True)
    description = models.TextField(blank=True)
    cover = models.ImageField(upload_to="covers/", blank=True)
    palette = models.PositiveSmallIntegerField(
        default=0, help_text="Spine color on the home page shelf, 0 to 7."
    )

    class Meta:
        ordering = ["artist__name", "year"]

    def __str__(self):
        return f"{self.artist}: {self.title}"

    def get_absolute_url(self):
        return reverse("album", args=[self.slug])


class Variant(models.Model):
    """One sellable version of an album: a specific pressing with its own stock."""

    album = models.ForeignKey(Album, on_delete=models.CASCADE, related_name="variants")
    sku = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=100, help_text="For example: Black vinyl")
    price = models.DecimalField(
        max_digits=8, decimal_places=2, validators=[MinValueValidator(0)]
    )
    stock = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["price", "pk"]

    def __str__(self):
        return f"{self.album} ({self.name})"


class Cart(models.Model):
    """Belongs to a user, or to a guest whose session stores the cart's id."""

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, null=True, blank=True, related_name="cart"
    )
    updated_at = models.DateTimeField(auto_now=True)

    def lines(self):
        return self.items.select_related("variant__album__artist")

    def total(self):
        return sum(item.line_total for item in self.lines())


class CartItem(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(Variant, on_delete=models.CASCADE)
    quantity = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["cart", "variant"], name="one_line_per_variant"),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="cart_quantity_positive"),
        ]

    @property
    def line_total(self):
        return self.variant.price * self.quantity


class WishlistItem(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="wishlist")
    variant = models.ForeignKey(Variant, on_delete=models.CASCADE)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-added_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "variant"], name="one_wish_per_variant")
        ]


class Order(models.Model):
    class Status(models.TextChoices):
        PAID = "paid", "Paid"
        SHIPPED = "shipped", "Shipped"
        CANCELLED = "cancelled", "Cancelled"

    # A random public id, so order URLs don't reveal how many orders exist.
    number = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="orders")
    # Generated when the payment page is shown. Submitting twice cannot order twice.
    checkout_id = models.UUIDField(editable=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PAID)
    payment_ref = models.CharField(max_length=40)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    ship_name = models.CharField("Full name", max_length=120)
    ship_line1 = models.CharField("Street address", max_length=200)
    ship_line2 = models.CharField("Apartment or suite", max_length=200, blank=True)
    ship_city = models.CharField("City", max_length=100)
    ship_region = models.CharField("State", max_length=100)
    ship_postcode = models.CharField("ZIP code", max_length=20)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "checkout_id"], name="one_order_per_checkout")
        ]

    def __str__(self):
        return self.short_number

    @property
    def short_number(self):
        return str(self.number)[:8].upper()

    def get_absolute_url(self):
        return reverse("order", args=[self.number])


class OrderItem(models.Model):
    """Copies the title and price, so later catalog edits never change old orders."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(Variant, on_delete=models.SET_NULL, null=True)
    description = models.CharField(max_length=520)
    unit_price = models.DecimalField(max_digits=8, decimal_places=2)
    quantity = models.PositiveSmallIntegerField()

    @property
    def line_total(self):
        return self.unit_price * self.quantity
