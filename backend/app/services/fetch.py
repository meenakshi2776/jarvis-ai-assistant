"""Fetches public web pages on a user's behalf without letting them reach private networks."""

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

MAX_BYTES = 2_000_000
MAX_REDIRECTS = 4


class FetchError(ValueError):
    pass


def public_address(host: str, port: int) -> str:
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise FetchError("That address could not be found.") from None
    for address in found:
        ip = ipaddress.ip_address(address.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise FetchError("That address is not on the public internet.")
    return sorted(found, key=lambda a: ":" in a)[0]


def fetch(url: str, client: httpx.Client | None = None) -> tuple[str, str, bytes]:
    """Return (final URL, content type, body).

    The connection goes to the address that was checked, so a DNS answer that changes between the
    check and the request cannot redirect it to an internal host. Redirects are checked again.
    """
    own = client is None
    client = client or httpx.Client(timeout=15, trust_env=False)
    try:
        for _ in range(MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise FetchError("Only http and https addresses are supported.")
            if parts.username or parts.password:
                raise FetchError("Addresses containing a login are not supported.")
            port = parts.port or (443 if parts.scheme == "https" else 80)
            if port not in (80, 443):
                raise FetchError("Only the standard web ports are supported.")
            address = public_address(parts.hostname, port)
            netloc = f"[{address}]" if ":" in address else address
            target = f"{parts.scheme}://{netloc}:{port}{parts.path or '/'}"
            if parts.query:
                target += "?" + parts.query
            with client.stream(
                "GET",
                target,
                headers={
                    "Host": parts.hostname,
                    "User-Agent": "JarvisAssistant/1.0 (page fetched at a user's request)",
                    "Accept": "text/html,text/plain,application/xml;q=0.9",
                },
                extensions={"sni_hostname": parts.hostname},
                follow_redirects=False,
            ) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                if response.status_code >= 400:
                    raise FetchError(f"The site answered with an error ({response.status_code}).")
                body = b""
                for part in response.iter_bytes():
                    body += part
                    if len(body) > MAX_BYTES:
                        raise FetchError("That page is too large.")
                return url, response.headers.get("content-type", ""), body
        raise FetchError("That address redirects too many times.")
    except (httpx.HTTPError, ValueError) as exc:
        if isinstance(exc, FetchError):
            raise
        raise FetchError("The page could not be loaded.") from exc
    finally:
        if own:
            client.close()


def readable(url: str) -> dict:
    final, content_type, body = fetch(url)
    if "html" in content_type:
        soup = BeautifulSoup(body, "html.parser")
        title = soup.title.get_text(strip=True) if soup.title else ""
        for tag in soup(["script", "style", "nav", "footer", "aside", "form", "noscript", "svg"]):
            tag.decompose()
        root = soup.find("article") or soup.find("main") or soup.body or soup
        text = "\n".join(line for line in root.get_text("\n", strip=True).splitlines() if line)
    elif content_type.startswith("text/"):
        title, text = "", body.decode("utf-8", "replace")
    else:
        raise FetchError("That address is not a readable web page.")
    if not text.strip():
        raise FetchError("No readable text was found. The page may need JavaScript.")
    return {"url": final, "title": title[:200], "text": text[:12000], "cut": len(text) > 12000}
