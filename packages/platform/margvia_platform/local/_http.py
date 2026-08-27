"""HTTP policy for local task delivery."""

import httpx

LOCAL_DELIVERY_TIMEOUT = httpx.Timeout(120.0, connect=5.0)
