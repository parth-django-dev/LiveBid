"""Bound catalog cache cardinality and invalidate all variants together."""

PAGE_KEYS = {page: f"catalog_live_{page}" for page in range(1, 4)}
CATALOG_KEYS = ("active_auctions_list", *PAGE_KEYS.values())
