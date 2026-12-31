from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from . import views
from .forms import LoginForm

urlpatterns = [
    path("", views.home, name="home"),
    path("albums/<slug:slug>/", views.album, name="album"),
    path("register/", views.register, name="register"),
    path(
        "login/",
        LoginView.as_view(
            template_name="store/login.html",
            authentication_form=LoginForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("cart/", views.cart, name="cart"),
    path("cart/add/<int:variant_id>/", views.cart_add, name="cart_add"),
    path("cart/items/<int:item_id>/", views.cart_update, name="cart_update"),
    path("wishlist/", views.wishlist, name="wishlist"),
    path("wishlist/<int:variant_id>/", views.wishlist_toggle, name="wishlist_toggle"),
    path("checkout/", views.checkout_shipping, name="checkout_shipping"),
    path("checkout/payment/", views.checkout_payment, name="checkout_payment"),
    path("orders/", views.orders, name="orders"),
    path("orders/<uuid:number>/", views.order, name="order"),
]
