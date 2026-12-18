from slowapi import Limiter
from slowapi.util import get_remote_address

# Limiteur de secours par processus. En production multi-instance, compléter
# par un quota partagé (Redis/edge) avant d'ouvrir largement les inscriptions.
limiter = Limiter(key_func=get_remote_address, default_limits=[])
