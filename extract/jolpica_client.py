"""
Rate-limited client for the Jolpica F1 API (Ergast-compatible successor).

Base URL: https://api.jolpi.ca/ergast/f1/
Limits (unauthenticated, as of build time): 4 req/sec burst, 500 req/hour sustained.
Docs: https://github.com/jolpica/jolpica-f1/blob/main/docs/README.md

Verify limits/endpoints at build time — Jolpica is pre-1.0 and explicitly
warns these will change as they roll out token auth and a new native API.
"""

import time
import logging
from typing import Iterator, Any

import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://api.jolpi.ca/ergast/f1"

# Conservative throttle: stay well under 4/sec burst.
# 0.30s between requests => ~3.3/sec worst case, comfortably safe.
MIN_INTERVAL_SECONDS = 0.30

# Jolpica allows up to 1000 per page; 100 keeps responses small and predictable.
PAGE_SIZE = 100

# Retry/backoff for 429s and transient 5xx.
MAX_RETRIES = 5
BACKOFF_BASE_SECONDS = 2.0  # 2, 4, 8, 16, 32


class JolpicaClient:
    """A minimal, polite client. Handles throttling, pagination, and retries."""

    def __init__(self, base_url: str = BASE_URL, page_size: int = PAGE_SIZE):
        self.base_url = base_url.rstrip("/")
        self.page_size = page_size
        self._session = requests.Session()
        self._session.headers.update(
            {"User-Agent": "f1-data-pipeline/0.1 (personal portfolio project)"}
        )
        self._last_request_time = 0.0

    def _throttle(self) -> None:
        """Sleep just enough to respect the burst limit."""
        elapsed = time.monotonic() - self._last_request_time
        if elapsed < MIN_INTERVAL_SECONDS:
            time.sleep(MIN_INTERVAL_SECONDS - elapsed)
        self._last_request_time = time.monotonic()

    def _get(self, path: str, params: dict[str, Any]) -> dict:
        """
        Fetch one page. Returns the parsed 'MRData' object.
        Retries on 429 (throttled) and 5xx with exponential backoff.
        """
        # Path must end in / per Jolpica docs.
        url = f"{self.base_url}/{path.strip('/')}/"

        for attempt in range(1, MAX_RETRIES + 1):
            self._throttle()
            try:
                resp = self._session.get(url, params=params, timeout=30)
            except requests.RequestException as exc:
                # Network hiccup — back off and retry.
                wait = BACKOFF_BASE_SECONDS ** attempt
                logger.warning(
                    "Request error (%s) on %s [attempt %d/%d]; retrying in %.0fs",
                    exc, url, attempt, MAX_RETRIES, wait,
                )
                time.sleep(wait)
                continue

            if resp.status_code == 200:
                return resp.json()["MRData"]

            if resp.status_code == 429:
                # Respect Retry-After if the server sends it; else exponential.
                retry_after = resp.headers.get("Retry-After")
                wait = float(retry_after) if retry_after else BACKOFF_BASE_SECONDS ** attempt
                logger.warning(
                    "Throttled (429) on %s [attempt %d/%d]; waiting %.0fs",
                    url, attempt, MAX_RETRIES, wait,
                )
                time.sleep(wait)
                continue

            if 500 <= resp.status_code < 600:
                wait = BACKOFF_BASE_SECONDS ** attempt
                logger.warning(
                    "Server error (%d) on %s [attempt %d/%d]; retrying in %.0fs",
                    resp.status_code, url, attempt, MAX_RETRIES, wait,
                )
                time.sleep(wait)
                continue

            # 4xx other than 429 == our bug (bad path/params). Don't retry.
            resp.raise_for_status()

        raise RuntimeError(f"Exhausted {MAX_RETRIES} retries for {url}")

    def paginate(self, path: str) -> Iterator[dict]:
        """
        Yield every 'MRData' page for an endpoint, walking offsets until
        we've seen all rows. Callers extract the table they care about.
        """
        offset = 0
        while True:
            params = {"limit": self.page_size, "offset": offset}
            mrdata = self._get(path, params)

            yield mrdata

            total = int(mrdata["total"])
            offset += self.page_size
            if offset >= total:
                break


if __name__ == "__main__":
    # Smoke test: pull 2025 race results, count how many result rows we got.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    client = JolpicaClient()
    race_count = 0
    result_count = 0

    for page in client.paginate("2025/results"):
        races = page["RaceTable"]["Races"]
        for race in races:
            race_count += 1
            result_count += len(race.get("Results", []))

    print(f"2025 season: {race_count} races, {result_count} result rows")