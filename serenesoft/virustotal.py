"""VirusTotal API v3 client — hash lookups only.

Only the SHA-256 digest of a file is sent to VirusTotal; the file itself is
never uploaded.  The public (free) API allows 4 requests per minute, so the
client enforces a minimum interval between network calls and caches answers
on disk for a day, which keeps repeated scans cheap.

The API key comes from the caller (the Malware Scanner page stores it in
QSettings) or, when empty, from the ``VIRUSTOTAL_API_KEY`` environment
variable.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass

VT_API_BASE = "https://www.virustotal.com/api/v3"
DEFAULT_MIN_INTERVAL = 15.0  # 4 requests/min — public API limit
DEFAULT_CACHE_TTL = 24 * 3600
MAX_CACHE_ENTRIES = 5000


class VirusTotalError(Exception):
    """A VirusTotal request failed (network, bad key, rate limit)."""


@dataclass
class VTResult:
    """What VirusTotal knows about one file hash."""

    sha256: str
    found: bool = False
    malicious: int = 0
    suspicious: int = 0
    harmless: int = 0
    undetected: int = 0
    total: int = 0
    name: str = ""
    permalink: str = ""
    cached: bool = False

    @property
    def flagged(self) -> bool:
        """True when at least one engine flagged the file."""
        return self.found and (self.malicious > 0 or self.suspicious > 0)

    def summary(self) -> str:
        if not self.found:
            return "VirusTotal: no record of this file (hash never seen there)"
        text = f"VirusTotal: {self.malicious} malicious"
        if self.suspicious:
            text += f", {self.suspicious} suspicious"
        text += f" of {self.total} engines"
        if self.name:
            text += f" · {self.name}"
        if self.cached:
            text += " (cached)"
        return text


def sha256_file(path: str, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def default_cache_path() -> str:
    return os.path.join(
        os.path.expanduser("~"), ".cache", "SereneSoft", "utilities", "vt-cache.json"
    )


class VirusTotalClient:
    """Look up file hashes on VirusTotal with rate limiting + on-disk cache."""

    def __init__(
        self,
        api_key: str = "",
        cache_path: str | None = None,
        min_interval: float = DEFAULT_MIN_INTERVAL,
        cache_ttl: float = DEFAULT_CACHE_TTL,
        timeout: float = 20.0,
    ) -> None:
        self.api_key = (api_key or os.environ.get("VIRUSTOTAL_API_KEY", "")).strip()
        self.cache_path = cache_path or default_cache_path()
        self.min_interval = min_interval
        self.cache_ttl = cache_ttl
        self.timeout = timeout
        self._last_request = 0.0
        self._cache: dict[str, dict] = self._load_cache()

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    # -- cache --------------------------------------------------------------

    def _load_cache(self) -> dict[str, dict]:
        try:
            with open(self.cache_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_cache(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
            if len(self._cache) > MAX_CACHE_ENTRIES:
                ordered = sorted(
                    self._cache.items(), key=lambda item: item[1].get("ts", 0), reverse=True
                )
                self._cache = dict(ordered[:MAX_CACHE_ENTRIES])
            with open(self.cache_path, "w", encoding="utf-8") as handle:
                json.dump(self._cache, handle)
        except OSError:
            pass

    def _cached(self, sha256: str) -> VTResult | None:
        entry = self._cache.get(sha256)
        if not isinstance(entry, dict):
            return None
        if time.time() - float(entry.get("ts", 0) or 0) > self.cache_ttl:
            return None
        try:
            result = VTResult(**entry.get("result", {}))
        except TypeError:
            return None
        result.cached = True
        return result

    def _store(self, result: VTResult) -> None:
        payload = asdict(result)
        payload["cached"] = False
        self._cache[result.sha256] = {"ts": time.time(), "result": payload}
        self._save_cache()

    # -- network ------------------------------------------------------------

    def _wait_for_slot(self, cancel_check=None) -> None:
        """Block until the rate-limit interval since the last call has passed."""
        while True:
            if self._last_request <= 0:
                return
            remaining = self.min_interval - (time.monotonic() - self._last_request)
            if remaining <= 0:
                return
            if cancel_check is not None and cancel_check():
                raise VirusTotalError("cancelled")
            time.sleep(min(remaining, 0.5))

    def _get(self, url: str) -> tuple[int, bytes]:
        request = urllib.request.Request(
            url,
            headers={"x-apikey": self.api_key, "Accept": "application/json"},
        )
        self._last_request = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read()
            except OSError:
                body = b""
            return exc.code, body or b""
        except (urllib.error.URLError, OSError) as exc:
            raise VirusTotalError(f"Network error: {exc}")

    # -- lookups ------------------------------------------------------------

    def lookup_hash(self, sha256: str, cancel_check=None) -> VTResult:
        """Look up one SHA-256 digest.  Returns a cached answer when possible."""
        sha256 = (sha256 or "").strip().lower()
        if len(sha256) != 64:
            raise VirusTotalError("Not a SHA-256 digest.")
        if not self.api_key:
            raise VirusTotalError("No VirusTotal API key set.")

        cached = self._cached(sha256)
        if cached is not None:
            return cached

        self._wait_for_slot(cancel_check)
        status, body = self._get(f"{VT_API_BASE}/files/{sha256}")

        if status == 404:
            result = VTResult(
                sha256=sha256,
                found=False,
                permalink=f"https://www.virustotal.com/gui/file/{sha256}",
            )
            self._store(result)
            return result
        if status in (401, 403):
            raise VirusTotalError(f"VirusTotal rejected the API key (HTTP {status}).")
        if status == 429:
            raise VirusTotalError("VirusTotal rate limit reached (HTTP 429) — try again soon.")
        if status != 200:
            raise VirusTotalError(f"VirusTotal returned HTTP {status}.")

        try:
            payload = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            raise VirusTotalError("VirusTotal sent an unreadable response.")

        attributes = (payload.get("data") or {}).get("attributes") or {}
        stats = attributes.get("last_analysis_stats") or {}
        total = 0
        for value in stats.values():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                total += int(value)

        result = VTResult(
            sha256=sha256,
            found=True,
            malicious=int(stats.get("malicious", 0) or 0),
            suspicious=int(stats.get("suspicious", 0) or 0),
            harmless=int(stats.get("harmless", 0) or 0),
            undetected=int(stats.get("undetected", 0) or 0),
            total=total,
            name=str(
                attributes.get("suggested_threat_label")
                or attributes.get("meaningful_name")
                or ""
            ),
            permalink=f"https://www.virustotal.com/gui/file/{sha256}",
        )
        self._store(result)
        return result

    def lookup_file(self, path: str, cancel_check=None) -> VTResult:
        """Hash a local file and look the digest up."""
        return self.lookup_hash(sha256_file(path), cancel_check=cancel_check)
