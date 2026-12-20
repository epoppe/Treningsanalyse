"""
Cache Manager for Treningsanalyse
Provides hybrid caching: Redis (persistent) + in-memory (fast fallback)
"""
from copy import deepcopy
from typing import Dict, Any, Iterable, Optional
import hashlib
import json
import logging
from .redis_cache import get_redis_cache, RedisCache

logger = logging.getLogger(__name__)

class CacheManager:
    """Manages caching for TSS, power calculations, and summaries with Redis + in-memory fallback"""
    
    def __init__(self, max_size: int = 1000, use_redis: bool = True):
        self.max_size = max_size
        self.use_redis = use_redis
        
        # In-memory cache (fallback)
        self._tss_cache: Dict[str, Dict[str, Any]] = {}
        self._power_cache: Dict[str, Dict[str, Any]] = {}
        self._summary_cache: Dict[str, Any] = {}
        
        # Redis cache (persistent)
        self.redis: Optional[RedisCache] = None
        if use_redis:
            try:
                self.redis = get_redis_cache()
                if self.redis.is_available():
                    logger.info("Redis cache aktivert for CacheManager")
                else:
                    logger.info("Redis ikke tilgjengelig, bruker kun in-memory cache")
                    self.redis = None
            except Exception as e:
                logger.warning(f"Kunne ikke aktivere Redis: {e}. Bruker in-memory cache.")
                self.redis = None
    
    def get_cache_key(self, prefix: str, *args, **kwargs) -> str:
        """Generate a unique cache key from arguments"""
        # Kombiner prefix med args og kwargs
        data = {
            'prefix': prefix,
            'args': args,
            'kwargs': sorted(kwargs.items())
        }
        key_string = json.dumps(data, sort_keys=True, default=str)
        return hashlib.sha256(key_string.encode()).hexdigest()

    @staticmethod
    def _activity_key(kind: str, activity_id: str) -> str:
        # Ett spor per metrikk/aktivitet: presis sletting uten Redis KEYS/SCAN.
        # Eget navnerom hindrer at eldre klienter tolker metadata som verdier.
        return f"metrics:v2:{kind}:{activity_id}"

    def _get_metric(self, kind: str, activity_id: str, fingerprint: Optional[str]) -> Any:
        memory = self._tss_cache if kind == "tss" else self._power_cache
        key = self._activity_key(kind, activity_id)
        if self.redis and self.redis.is_available():
            # Et Redis-miss kan bety at en annen prosess har invalidert verdien.
            entry = self.redis.get(key)
            if entry != memory.get(key):
                memory.pop(key, None)
        else:
            entry = memory.get(key)
        if not isinstance(entry, dict) or "fingerprint" not in entry:
            return None
        if entry["fingerprint"] != fingerprint:
            return None
        return deepcopy(entry.get("value"))

    def _set_metric(self, kind: str, activity_id: str, value: Any, fingerprint: Optional[str]) -> None:
        memory = self._tss_cache if kind == "tss" else self._power_cache
        key = self._activity_key(kind, activity_id)
        entry = {"fingerprint": fingerprint, "value": deepcopy(value)}
        if self.redis and self.redis.is_available():
            self.redis.set(key, entry, ttl=86400)
        if self.max_size > 0:
            if key not in memory and len(memory) >= self.max_size:
                memory.pop(next(iter(memory)), None)
            memory[key] = entry

    def get_tss(self, activity_id: str, *, fingerprint: Optional[str] = None) -> Optional[float]:
        return self._get_metric("tss", activity_id, fingerprint)

    def set_tss(self, activity_id: str, tss_value: float, *, fingerprint: Optional[str] = None) -> None:
        self._set_metric("tss", activity_id, tss_value, fingerprint)

    def get_power(self, activity_id: str, *, fingerprint: Optional[str] = None) -> Optional[Dict[str, Any]]:
        return self._get_metric("power", activity_id, fingerprint)

    def set_power(
        self, activity_id: str, power_data: Dict[str, Any], *, fingerprint: Optional[str] = None
    ) -> None:
        self._set_metric("power", activity_id, power_data, fingerprint)
    
    def get_summary(self, cache_key: str) -> Optional[Any]:
        """Hent summary fra cache"""
        return self._summary_cache.get(cache_key)
    
    def set_summary(self, cache_key: str, summary_data: Any, ttl_seconds: int = 3600):
        """Lagre summary i cache med TTL"""
        if len(self._summary_cache) >= self.max_size:
            # Fjern eldste entry hvis cache er full (FIFO)
            first_key = next(iter(self._summary_cache))
            del self._summary_cache[first_key]
        self._summary_cache[cache_key] = {
            'data': summary_data,
            'timestamp': __import__('time').time(),
            'ttl': ttl_seconds
        }
        logger.debug(f"Cached summary with key {cache_key}")
    
    def is_summary_valid(self, cache_key: str) -> bool:
        """Sjekk om cached summary er fortsatt gyldig (ikke utløpt)"""
        if cache_key not in self._summary_cache:
            return False
        
        cached = self._summary_cache[cache_key]
        import time
        age = time.time() - cached['timestamp']
        return age < cached['ttl']
    
    def invalidate_activity(
        self,
        activity_id: str,
        *,
        cache_types: Optional[Iterable[str]] = None,
    ) -> Dict[str, bool]:
        """Invalider cache for én aktivitet (minne + Redis).

        cache_types: 'tss', 'power', eller None = begge aktivitets-cacher.
        """
        types = set(cache_types) if cache_types is not None else {"tss", "power"}
        result = {"tss": False, "power": False}

        for kind, memory in (("tss", self._tss_cache), ("power", self._power_cache)):
            if kind not in types:
                continue
            key = self._activity_key(kind, activity_id)
            result[kind] = memory.pop(key, None) is not None
            if self.redis and self.redis.is_available():
                try:
                    result[kind] = self.redis.delete(key) or result[kind]
                except Exception as exc:
                    logger.debug("Redis-invalidation feilet for %s: %s", key, exc)

        logger.debug("Invaliderte cache for aktivitet %s: %s", activity_id, result)
        return result

    def clear_cache(self, cache_type: Optional[str] = None):
        """Tøm cache. Hvis cache_type er spesifisert, tøm kun den typen."""
        if cache_type == 'tss':
            self._tss_cache.clear()
            logger.info("TSS cache cleared")
        elif cache_type == 'power':
            self._power_cache.clear()
            logger.info("Power cache cleared")
        elif cache_type == 'summary':
            self._summary_cache.clear()
            logger.info("Summary cache cleared")
        else:
            # Tøm alt
            self._tss_cache.clear()
            self._power_cache.clear()
            self._summary_cache.clear()
            logger.info("All caches cleared")
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Få statistikk over cache-bruk (både Redis og in-memory)"""
        stats = {
            'memory': {
                'tss_count': len(self._tss_cache),
                'power_count': len(self._power_cache),
                'summary_count': len(self._summary_cache),
                'total': len(self._tss_cache) + len(self._power_cache) + len(self._summary_cache)
            }
        }
        
        # Legg til Redis stats hvis tilgjengelig
        if self.redis and self.redis.is_available():
            stats['redis'] = self.redis.get_stats()
        else:
            stats['redis'] = {'enabled': False, 'status': 'not_available'}
        
        return stats


# Global cache instance
_cache_manager: Optional[CacheManager] = None

def get_cache_manager() -> CacheManager:
    """Get or create global cache manager instance"""
    global _cache_manager
    if _cache_manager is None:
        _cache_manager = CacheManager(max_size=1000)
        logger.info("Cache manager initialized")
    return _cache_manager



