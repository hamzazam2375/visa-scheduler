from urllib.parse import quote

import requests


class ProxyManager:
    """Proxy for one browser instance, built from that instance's config."""

    def __init__(self, cfg: dict):
        host = str(cfg.get("proxy_host") or "").strip()
        if not host:
            self.proxy = None  # no proxy configured
            return

        port = int(cfg.get("proxy_port") or 0)
        username = str(cfg.get("proxy_username") or "")
        password = str(cfg.get("proxy_password") or "")

        auth = ""
        if username:
            auth = f"{quote(username, safe='')}:{quote(password, safe='')}@"
        proxy_url = f"http://{auth}{host}:{port}"

        self.proxy = {
            "http": proxy_url,
            "https": proxy_url
        }

    def get_ip(self):
        response = requests.get(
            "https://api.ipify.org",
            proxies=self.proxy,
            timeout=30
        )
        return response.text
