"""Back-compat shim: the connection module lives in infrastructure.iqoption."""
from ..infrastructure.iqoption.connection import IQ_Option, connect_to_iqoption  # noqa: F401
