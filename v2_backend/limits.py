from slowapi import Limiter
from slowapi.util import get_remote_address

# Rate limiting local au processus. Ajouter un stockage partagé (Redis) avant
# tout déploiement multi-instance ou ouverture publique à grande échelle.
limiter = Limiter(key_func=get_remote_address, default_limits=[])
