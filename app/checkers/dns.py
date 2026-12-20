import asyncio

import dns.asyncresolver
import dns.exception
import dns.resolver


async def check_dns(target: str, expected_value: str | None, timeout: int):
    resolver = dns.asyncresolver.Resolver()
    resolver.timeout = timeout
    resolver.lifetime = timeout
    queries = await asyncio.gather(
        resolver.resolve(target, "A", raise_on_no_answer=False),
        resolver.resolve(target, "AAAA", raise_on_no_answer=False),
        resolver.resolve(target, "CNAME", raise_on_no_answer=False),
        return_exceptions=True,
    )
    values = []
    for answer in queries:
        if isinstance(answer, Exception):
            continue
        values.extend(str(record).rstrip(".") for record in answer)
    if not values:
        return False, None, "DNS resolution returned no A/AAAA records"
    if expected_value and expected_value.lower().rstrip(".") not in {
        value.lower() for value in values
    }:
        return False, None, "Expected DNS value was not found"
    return True, None, None
