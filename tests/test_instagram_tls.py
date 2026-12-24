"""Exercise the direct TLS path with no network or access token."""

import ssl
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

from urllib3.util.ssl_match_hostname import CertificateError

import doh


HOST = "graph.instagram.com"
IP = "192.0.2.1"


def blocked():
    exc = ssl.SSLError("HTTP response during handshake")
    exc.reason = "WRONG_VERSION_NUMBER"
    return exc


class InstagramTLS(unittest.TestCase):
    def setUp(self):
        self.session = doh.session(retry_without_sni=HOST)
        self.addCleanup(self.session.close)
        self.adapter = self.session.get_adapter("https://" + HOST)
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.resolve = stack.enter_context(patch("doh.resolve", return_value=[IP]))
        sock = Mock()
        sock.getpeername.return_value = (IP, 443)
        stack.enter_context(patch("doh._conn.create_connection", return_value=sock))
        self.wrap = stack.enter_context(patch("urllib3.connection.ssl_wrap_socket"))

    def connection(self, host=HOST):
        conn = self.adapter.poolmanager.connection_from_host(host, scheme="https")._new_conn()
        self.addCleanup(conn.close)
        return conn

    def test_normal_handshake_uses_hostname_once(self):
        self.connection().connect()
        self.assertEqual(self.wrap.call_count, 1)
        self.assertEqual(self.wrap.call_args.kwargs["server_hostname"], HOST)

    def test_retry_keeps_host_and_verifies_certificate(self):
        tls = Mock()
        tls.getpeercert.return_value = {"subjectAltName": (("DNS", "*.instagram.com"),)}
        self.wrap.side_effect = [blocked(), tls]
        conn = self.connection()
        conn.connect()
        self.assertTrue(conn.is_verified)
        self.assertEqual(conn.host, HOST)
        self.assertEqual([c.kwargs["server_hostname"] for c in self.wrap.call_args_list],
                         [HOST, IP])
        self.assertEqual(self.wrap.call_args.kwargs["ssl_context"].verify_mode,
                         ssl.CERT_REQUIRED)
        tls.getpeercert.assert_called_once()
        self.assertIsNone(conn.server_hostname)
        self.assertIsNone(conn.assert_hostname)

    def test_retry_rejects_wrong_certificate(self):
        tls = Mock()
        tls.getpeercert.return_value = {"subjectAltName": (("DNS", "wrong.example"),)}
        self.wrap.side_effect = [blocked(), tls]
        with patch("urllib3.connection.log.warning"):
            with self.assertRaisesRegex(CertificateError, HOST):
                self.connection().connect()
        tls.close.assert_called_once()
        tls.sendall.assert_not_called()

    def test_no_retry_on_other_hosts_or_other_tls_errors(self):
        for host, error in (("other.example", blocked()),
                            (HOST, ssl.SSLCertVerificationError("untrusted")),
                            (HOST, ssl.SSLError("unknown TLS error"))):
            with self.subTest(host=host, error=error):
                self.wrap.reset_mock()
                self.wrap.side_effect = error
                with self.assertRaises(ssl.SSLError) as exc:
                    self.connection(host).connect()
                self.assertIs(exc.exception, error)
                self.assertEqual(self.wrap.call_count, 1)

    def test_never_retries_twice(self):
        self.wrap.side_effect = blocked()
        with self.assertRaises(ssl.SSLError):
            self.connection().connect()
        self.assertEqual(self.wrap.call_count, 2)

    def test_dns_fallback_can_be_disabled_independently(self):
        with doh.session("off", retry_without_sni=HOST) as session:
            self.adapter = session.get_adapter("https://" + HOST)
            self.wrap.side_effect = blocked()
            with self.assertRaises(ssl.SSLError):
                self.connection().connect()
            self.resolve.assert_not_called()
            self.assertEqual(self.wrap.call_count, 2)

    def test_default_session_does_not_retry(self):
        with doh.session() as session:
            self.adapter = session.get_adapter("https://" + HOST)
            self.wrap.side_effect = blocked()
            with self.assertRaises(ssl.SSLError):
                self.connection().connect()
            self.assertEqual(self.wrap.call_count, 1)

    def test_proxy_manager_does_not_use_direct_connection(self):
        manager = self.adapter.proxy_manager_for("http://proxy.example:8080")
        pool = manager.connection_from_host(HOST, scheme="https")
        self.assertFalse(issubclass(pool.ConnectionCls, doh._Connection))
