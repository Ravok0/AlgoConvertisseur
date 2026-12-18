"""Rate limiting helpers aware of Render's reverse proxy."""
from ipaddress import ip_address

from slowapi import Limiter
from slowapi.util import get_remote_address


def get_client_ip(request):
    """Return the visitor IP forwarded by Render, or the direct peer locally.

    Render places the original visitor address at the beginning of
    X-Forwarded-For. Validate it before using it as a rate-limit key.
    """
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for:
        candidate = forwarded_for.split(",", 1)[0].strip()
        try:
            return str(ip_address(candidate))
        except ValueError:
            pass
    return get_remote_address(request)


limiter = Limiter(key_func=get_client_ip, default_limits=[])
