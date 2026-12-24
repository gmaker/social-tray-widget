"""Proxy selection without touching the registry or making network calls."""

import unittest
from unittest.mock import Mock, patch

import run

run._load_package()
from social_widget import proxy
from social_widget.providers.instagram import InstagramProvider


class InstagramProxy(unittest.TestCase):
    def setUp(self):
        self.provider = InstagramProvider({}, Mock())
        self.http = self.provider._http
        self.addCleanup(self.http.close)

    def test_system_proxy_changes_between_polls(self):
        servers = {"https": "web.example:8080", "socks": "socks.example:1080"}
        with patch.object(proxy, "_windows_proxy_servers", return_value=servers), \
                patch.object(proxy.urllib.request, "proxy_bypass", return_value=False):
            self.provider._configure_proxy()
            self.assertEqual(self.http.proxies, {"https": "http://web.example:8080"})
            self.assertFalse(self.http.trust_env)
            self.assertEqual(proxy.resolve_proxy("")["proxy_type"], "socks5")
            del servers["https"]
            self.provider._configure_proxy()
            self.assertEqual(self.http.proxies, {"https": "socks5h://socks.example:1080"})
            servers.clear()
            self.provider._configure_proxy()
            self.assertEqual(self.http.proxies, {})
            self.assertTrue(self.http.trust_env)

    def test_system_proxy_bypass(self):
        with patch.object(proxy, "_windows_proxy_servers", return_value={"https": "web:80"}), \
                patch.object(proxy.urllib.request, "proxy_bypass", return_value=True):
            self.provider._configure_proxy()
            self.assertEqual(self.http.proxies, {})

    def test_explicit_settings_override_system_and_environment(self):
        with patch.object(proxy, "_windows_proxy_servers") as system:
            self.provider.config["proxy"] = "socks5://proxy.example:1080"
            self.provider._configure_proxy()
            self.assertEqual(self.http.proxies, {"https": "socks5h://proxy.example:1080"})
            self.assertFalse(self.http.trust_env)
            self.provider.config["proxy"] = "none"
            self.provider._configure_proxy()
            self.assertEqual(self.http.proxies, {})
            self.assertFalse(self.http.trust_env)
            system.assert_not_called()

    def test_invalid_proxy_fails_without_exposing_credentials(self):
        self.provider.config["proxy"] = "http://user:dummy@proxy.example:bad"
        with self.assertRaises(ValueError) as caught:
            self.provider._configure_proxy()
        self.assertNotIn("dummy", str(caught.exception))
