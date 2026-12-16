"""Back-compat shim: helpers live in infrastructure.iqoption.helpers."""


def __getattr__(name):
    from ..infrastructure.iqoption import helpers
    return getattr(helpers, name)
