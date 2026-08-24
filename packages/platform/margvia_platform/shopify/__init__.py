"""Shopify Admin API adapter (flag-gated real-store mode).

Import ``margvia_platform.shopify.client`` explicitly at the call site — never
from ``margvia_platform.__init__`` — so the default local/simulated path pays
no import cost and a guard test can assert the module stays out of
``sys.modules`` (same lazy-import discipline as the ``gcp/`` adapters).
Deviation notice: docs/shopify-connection.md.
"""
