"""Constants for SabiaNet Local."""
from datetime import timedelta

DOMAIN = "sabianet_local"
DEFAULT_HOST = "192.168.1.79"
SCAN_INTERVAL = timedelta(seconds=30)
# How long a value we just sent wins over older readings from the panel.
OPTIMISTIC_SECONDS = 30
# Re-read the panel this many seconds after a command.
REFRESH_AFTER_COMMAND = (3, 10)
