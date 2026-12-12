"""Use the same schema and exception classes as the host's data entry flows."""

from typing import TYPE_CHECKING

from homeassistant import data_entry_flow

# Both libraries can be installed together. Import availability alone cannot
# identify which markers HA recognizes or which Invalid errors it catches.
if TYPE_CHECKING or hasattr(data_entry_flow, "probatio"):
    import probatio as vol
else:
    import voluptuous as vol

__all__ = ["vol"]
