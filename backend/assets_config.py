"""
assets_config.py — Curated multi-sector USD crypto pairs available on BOTH
Coinbase Exchange and Kraken (public, zero-auth REST + WebSocket feeds).

30 pairs across 8 sectors so the dashboard can render:
- Price / OHLCV charts (1m / 1h / 1d)
- Cross-exchange spread comparisons (Coinbase vs Kraken)
- Sector dominance (donut / treemap / stacked bars)
- Correlation heatmap & volatility-vs-volume scatter
- Top movers, anomaly spikes, and Prophet forecasts
"""

ASSETS: list[dict] = [
    # ── Layer 1 / Majors (8) ──────────────────────────────────────────────────
    {
        "symbol": "BTC-USD", "name": "Bitcoin", "base_currency": "BTC",
        "quote_currency": "USD", "category": "Layer 1",
        "coinbase_id": "BTC-USD", "kraken_rest_pair": "XXBTZUSD", "kraken_ws_symbol": "BTC/USD",
    },
    {
        "symbol": "ETH-USD", "name": "Ethereum", "base_currency": "ETH",
        "quote_currency": "USD", "category": "Layer 1",
        "coinbase_id": "ETH-USD", "kraken_rest_pair": "XETHZUSD", "kraken_ws_symbol": "ETH/USD",
    },
    {
        "symbol": "SOL-USD", "name": "Solana", "base_currency": "SOL",
        "quote_currency": "USD", "category": "Layer 1",
        "coinbase_id": "SOL-USD", "kraken_rest_pair": "SOLUSD", "kraken_ws_symbol": "SOL/USD",
    },
    {
        "symbol": "ADA-USD", "name": "Cardano", "base_currency": "ADA",
        "quote_currency": "USD", "category": "Layer 1",
        "coinbase_id": "ADA-USD", "kraken_rest_pair": "ADAUSD", "kraken_ws_symbol": "ADA/USD",
    },
    {
        "symbol": "AVAX-USD", "name": "Avalanche", "base_currency": "AVAX",
        "quote_currency": "USD", "category": "Layer 1",
        "coinbase_id": "AVAX-USD", "kraken_rest_pair": "AVAXUSD", "kraken_ws_symbol": "AVAX/USD",
    },
    {
        "symbol": "DOT-USD", "name": "Polkadot", "base_currency": "DOT",
        "quote_currency": "USD", "category": "Layer 1",
        "coinbase_id": "DOT-USD", "kraken_rest_pair": "DOTUSD", "kraken_ws_symbol": "DOT/USD",
    },
    {
        "symbol": "NEAR-USD", "name": "NEAR Protocol", "base_currency": "NEAR",
        "quote_currency": "USD", "category": "Layer 1",
        "coinbase_id": "NEAR-USD", "kraken_rest_pair": "NEARUSD", "kraken_ws_symbol": "NEAR/USD",
    },
    {
        "symbol": "SUI-USD", "name": "Sui", "base_currency": "SUI",
        "quote_currency": "USD", "category": "Layer 1",
        "coinbase_id": "SUI-USD", "kraken_rest_pair": "SUIUSD", "kraken_ws_symbol": "SUI/USD",
    },

    # ── Payments / Legacy (4) ─────────────────────────────────────────────────
    {
        "symbol": "XRP-USD", "name": "XRP", "base_currency": "XRP",
        "quote_currency": "USD", "category": "Payments",
        "coinbase_id": "XRP-USD", "kraken_rest_pair": "XXRPZUSD", "kraken_ws_symbol": "XRP/USD",
    },
    {
        "symbol": "LTC-USD", "name": "Litecoin", "base_currency": "LTC",
        "quote_currency": "USD", "category": "Payments",
        "coinbase_id": "LTC-USD", "kraken_rest_pair": "XLTCZUSD", "kraken_ws_symbol": "LTC/USD",
    },
    {
        "symbol": "XLM-USD", "name": "Stellar", "base_currency": "XLM",
        "quote_currency": "USD", "category": "Payments",
        "coinbase_id": "XLM-USD", "kraken_rest_pair": "XXLMZUSD", "kraken_ws_symbol": "XLM/USD",
    },
    {
        "symbol": "BCH-USD", "name": "Bitcoin Cash", "base_currency": "BCH",
        "quote_currency": "USD", "category": "Payments",
        "coinbase_id": "BCH-USD", "kraken_rest_pair": "BCHUSD", "kraken_ws_symbol": "BCH/USD",
    },

    # ── Layer 2 / Scaling (3) ─────────────────────────────────────────────────
    {
        "symbol": "ARB-USD", "name": "Arbitrum", "base_currency": "ARB",
        "quote_currency": "USD", "category": "Layer 2",
        "coinbase_id": "ARB-USD", "kraken_rest_pair": "ARBUSD", "kraken_ws_symbol": "ARB/USD",
    },
    {
        "symbol": "OP-USD", "name": "Optimism", "base_currency": "OP",
        "quote_currency": "USD", "category": "Layer 2",
        "coinbase_id": "OP-USD", "kraken_rest_pair": "OPUSD", "kraken_ws_symbol": "OP/USD",
    },
    {
        "symbol": "POL-USD", "name": "Polygon", "base_currency": "POL",
        "quote_currency": "USD", "category": "Layer 2",
        "coinbase_id": "POL-USD", "kraken_rest_pair": "POLUSD", "kraken_ws_symbol": "POL/USD",
    },

    # ── DeFi / RWA (5) ────────────────────────────────────────────────────────
    {
        "symbol": "UNI-USD", "name": "Uniswap", "base_currency": "UNI",
        "quote_currency": "USD", "category": "DeFi",
        "coinbase_id": "UNI-USD", "kraken_rest_pair": "UNIUSD", "kraken_ws_symbol": "UNI/USD",
    },
    {
        "symbol": "AAVE-USD", "name": "Aave", "base_currency": "AAVE",
        "quote_currency": "USD", "category": "DeFi",
        "coinbase_id": "AAVE-USD", "kraken_rest_pair": "AAVEUSD", "kraken_ws_symbol": "AAVE/USD",
    },
    {
        "symbol": "LINK-USD", "name": "Chainlink", "base_currency": "LINK",
        "quote_currency": "USD", "category": "DeFi",
        "coinbase_id": "LINK-USD", "kraken_rest_pair": "LINKUSD", "kraken_ws_symbol": "LINK/USD",
    },
    {
        "symbol": "CRV-USD", "name": "Curve DAO", "base_currency": "CRV",
        "quote_currency": "USD", "category": "DeFi",
        "coinbase_id": "CRV-USD", "kraken_rest_pair": "CRVUSD", "kraken_ws_symbol": "CRV/USD",
    },
    {
        "symbol": "ONDO-USD", "name": "Ondo", "base_currency": "ONDO",
        "quote_currency": "USD", "category": "DeFi",
        "coinbase_id": "ONDO-USD", "kraken_rest_pair": "ONDOUSD", "kraken_ws_symbol": "ONDO/USD",
    },

    # ── AI & DePIN (3) ────────────────────────────────────────────────────────
    {
        "symbol": "RENDER-USD", "name": "Render", "base_currency": "RENDER",
        "quote_currency": "USD", "category": "AI & DePIN",
        "coinbase_id": "RENDER-USD", "kraken_rest_pair": "RENDERUSD", "kraken_ws_symbol": "RENDER/USD",
    },
    {
        "symbol": "FET-USD", "name": "Fetch.ai", "base_currency": "FET",
        "quote_currency": "USD", "category": "AI & DePIN",
        "coinbase_id": "FET-USD", "kraken_rest_pair": "FETUSD", "kraken_ws_symbol": "FET/USD",
    },
    {
        "symbol": "TAO-USD", "name": "Bittensor", "base_currency": "TAO",
        "quote_currency": "USD", "category": "AI & DePIN",
        "coinbase_id": "TAO-USD", "kraken_rest_pair": "TAOUSD", "kraken_ws_symbol": "TAO/USD",
    },

    # ── Meme / Community (4) ──────────────────────────────────────────────────
    {
        "symbol": "DOGE-USD", "name": "Dogecoin", "base_currency": "DOGE",
        "quote_currency": "USD", "category": "Meme",
        "coinbase_id": "DOGE-USD", "kraken_rest_pair": "XDGUSD", "kraken_ws_symbol": "DOGE/USD",
    },
    {
        "symbol": "SHIB-USD", "name": "Shiba Inu", "base_currency": "SHIB",
        "quote_currency": "USD", "category": "Meme",
        "coinbase_id": "SHIB-USD", "kraken_rest_pair": "SHIBUSD", "kraken_ws_symbol": "SHIB/USD",
    },
    {
        "symbol": "PEPE-USD", "name": "Pepe", "base_currency": "PEPE",
        "quote_currency": "USD", "category": "Meme",
        "coinbase_id": "PEPE-USD", "kraken_rest_pair": "PEPEUSD", "kraken_ws_symbol": "PEPE/USD",
    },
    {
        "symbol": "BONK-USD", "name": "Bonk", "base_currency": "BONK",
        "quote_currency": "USD", "category": "Meme",
        "coinbase_id": "BONK-USD", "kraken_rest_pair": "BONKUSD", "kraken_ws_symbol": "BONK/USD",
    },

    # ── Gaming / Metaverse (2) ────────────────────────────────────────────────
    {
        "symbol": "SAND-USD", "name": "The Sandbox", "base_currency": "SAND",
        "quote_currency": "USD", "category": "Gaming",
        "coinbase_id": "SAND-USD", "kraken_rest_pair": "SANDUSD", "kraken_ws_symbol": "SAND/USD",
    },
    {
        "symbol": "AXS-USD", "name": "Axie Infinity", "base_currency": "AXS",
        "quote_currency": "USD", "category": "Gaming",
        "coinbase_id": "AXS-USD", "kraken_rest_pair": "AXSUSD", "kraken_ws_symbol": "AXS/USD",
    },

    # ── Stablecoin / Peg Monitor (1) ──────────────────────────────────────────
    {
        "symbol": "USDT-USD", "name": "Tether", "base_currency": "USDT",
        "quote_currency": "USD", "category": "Stablecoin",
        "coinbase_id": "USDT-USD", "kraken_rest_pair": "USDTZUSD", "kraken_ws_symbol": "USDT/USD",
    },
]

ASSETS_BY_SYMBOL = {a["symbol"]: a for a in ASSETS}
KRAKEN_REST_TO_SYMBOL = {a["kraken_rest_pair"]: a["symbol"] for a in ASSETS}
KRAKEN_WS_TO_SYMBOL = {a["kraken_ws_symbol"]: a["symbol"] for a in ASSETS}
COINBASE_IDS = [a["coinbase_id"] for a in ASSETS]
