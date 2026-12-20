import httpx


async def check_http(target: str, timeout: int, expected_status: int, expected_keyword: str | None):
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        response = await client.get(target)
    error = None
    is_up = response.status_code == expected_status
    if expected_keyword and expected_keyword not in response.text:
        is_up = False
        error = "Expected keyword was not found"
    elif not is_up:
        error = f"Unexpected HTTP status: {response.status_code}"
    return is_up, response.status_code, error, None
