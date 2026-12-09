import aiohttp
from urllib.parse import quote_plus


async def shorten_url(api_url: str, api_key: str, target_url: str) -> str:
    """Shortens target_url using a standard ShrinkMe/GPLinks-compatible API."""
    if not api_url or not api_key:
        return target_url

    endpoint = f"{api_url.rstrip('/')}?api={quote_plus(api_key)}&url={quote_plus(target_url)}"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(endpoint, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    if isinstance(data, dict):
                        return data.get("shortenedUrl") or data.get("short_url") or target_url
    except Exception:
        pass
    return target_url
