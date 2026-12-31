from django.apps import AppConfig


class StoreConfig(AppConfig):
    name = "store"

    def ready(self):
        from . import auth, cart  # noqa: F401  (registers signal handlers)
