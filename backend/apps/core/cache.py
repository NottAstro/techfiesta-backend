"""A cache backend that refuses every operation: the configured state when `TF_CACHE_URL` is not set.

Rate limits and OTP lockouts live in the cache (SD-39, SD-42). Without a configured store they fail closed
(SD-40) and never fall back to a per-process memory cache that would weaken them. Every call raises, so
the limiter answers 503 `SERVER_ERROR` instead of allowing the request. Production refuses to start without
`TF_CACHE_URL` (config/settings/prod.py); only the test settings use an in-memory cache.
"""

from __future__ import annotations

from django.core.cache.backends.base import BaseCache


class CacheNotConfigured(RuntimeError):
    """TF_CACHE_URL is not set, so there is no rate-limit store."""


class UnavailableCache(BaseCache):
    def __init__(self, location, params):
        super().__init__(params)

    def _refuse(self, *args, **kwargs):
        raise CacheNotConfigured("No cache is configured: set TF_CACHE_URL.")

    add = get = set = touch = delete = clear = incr = decr = has_key = _refuse
    get_many = set_many = delete_many = _refuse
