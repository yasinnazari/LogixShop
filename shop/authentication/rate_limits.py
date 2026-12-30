import hashlib

from django.core.cache import cache


def client_ip(request):
    return request.META.get('REMOTE_ADDR', 'unknown')

def _bucket_keys(request, *, scope, identifier):
    for bucket in (f'ip:{client_ip(request)}', f'account:{identifier.lower()}'):
        digest = hashlib.sha256(f'{scope}:{bucket}'.encode()).hexdigest()
        yield f'auth-rate-limit:{scope}:{digest}'


# This Method Return True once either the IP or normalized account bucket exceeds its limit 
def is_rate_limited(request, *, scope, identifier, limit, window_seconds):
    limited = False

    for key in _bucket_keys(request, scope=scope, identifier=identifier):
        if cache.add(key, 1, timeout=window_seconds):
            continue

        try:
            count = cache.incr(key)

        except ValueError:
            # a concurrent expiry is harmless retry on the next request
            cache.add(key, 1, timeout=window_seconds)
            continue

        limited = limited or count > limit

    return limited


def refund_attempt(request, *, scope, identifier):
    """Take back one counted attempt, so that only failures use up the limit.

    Earlier failures stay counted. Clearing the counter instead would let an
    attacker reset the limit by logging in to their own account.
    """
    for key in _bucket_keys(request, scope=scope, identifier=identifier):
        try:
            cache.decr(key)
        except ValueError:
            # The window has already expired, so there is nothing to take back.
            pass
