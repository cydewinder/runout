from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Album, Artist, Order, OrderItem, User, Variant


@admin.register(User)
class StoreUserAdmin(UserAdmin):
    ordering = ["email"]
    list_display = ["email", "is_staff", "date_joined"]
    search_fields = ["email"]
    fieldsets = [
        (None, {"fields": ["email", "password"]}),
        ("Permissions", {"fields": ["is_active", "is_staff", "is_superuser", "groups"]}),
    ]
    add_fieldsets = [(None, {"fields": ["email", "usable_password", "password1", "password2"]})]


class VariantInline(admin.TabularInline):
    model = Variant
    extra = 1


@admin.register(Album)
class AlbumAdmin(admin.ModelAdmin):
    list_display = ["title", "artist", "genre", "year"]
    list_filter = ["genre"]
    search_fields = ["title", "artist__name"]
    prepopulated_fields = {"slug": ["title"]}
    inlines = [VariantInline]


admin.site.register(Artist)


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    readonly_fields = ["variant", "description", "unit_price", "quantity"]

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["short_number", "user", "status", "total", "created_at"]
    list_filter = ["status"]
    readonly_fields = ["number", "user", "checkout_id", "payment_ref", "total", "created_at"]
    inlines = [OrderItemInline]

    def has_add_permission(self, request):
        return False
