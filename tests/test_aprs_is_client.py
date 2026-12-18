import socket
import unittest

from aprs_is_client import APRSISReadOnlyClient


class FakeSocket:
    def __init__(self, lines):
        self.data = bytearray(lines)
        self.sent = []
        self.closed = False
        self.timeout = None
        self.idle_once = False

    def sendall(self, data):
        self.sent.append(bytes(data))

    def settimeout(self, value):
        self.timeout = value

    def recv(self, size):
        if self.idle_once:
            self.idle_once = False
            raise socket.timeout()
        if not self.data:
            return b""
        chunk = bytes(self.data[:size])
        del self.data[:size]
        return chunk

    def close(self):
        self.closed = True


class APRSISReadOnlyClientTests(unittest.TestCase):
    def test_login_is_unverified_read_only_and_filter_is_local(self):
        sock = FakeSocket(b"# logresp W6ABC unverified\r\n")
        calls = []
        def connector(address, timeout):
            calls.append((address, timeout))
            return sock

        client = APRSISReadOnlyClient("w6abc", connector=connector)
        client.connect()
        self.assertEqual(calls, [(("rotate.aprs2.net", 14580), 15.0)])
        self.assertEqual(sock.sent, [
            b"user W6ABC pass -1 vers LWeb-RP13 1.0 filter r/34.06/-118.46/50\r\n"
        ])
        self.assertEqual(list(client.iter_lines()), [b"# logresp W6ABC unverified\r\n"])
        client.close()
        self.assertTrue(sock.closed)

    def test_reads_server_lines_without_any_packet_send_api(self):
        payload = (
            b"# server ready\r\n"
            b"KF6YQV-10>APLRG1,TCPIP*:!3415.60N/11835.40W>LoRa iGate\r\n"
        )
        sock = FakeSocket(payload)
        client = APRSISReadOnlyClient("W6ABC", connector=lambda *_: sock).connect()
        lines = list(client.iter_lines())
        self.assertEqual(len(lines), 2)
        self.assertFalse(hasattr(client, "send_packet"))
        client.close()

    def test_rejects_invalid_callsign_filter_and_port(self):
        with self.assertRaises(ValueError):
            APRSISReadOnlyClient("NOT A CALL")
        with self.assertRaises(ValueError):
            APRSISReadOnlyClient("W6ABC", filter_spec="t/p")
        with self.assertRaises(ValueError):
            APRSISReadOnlyClient("W6ABC", filter_spec="r/91/-118/50")
        with self.assertRaises(ValueError):
            APRSISReadOnlyClient("W6ABC", port=0)

    def test_rejects_unbounded_or_unterminated_server_lines(self):
        sock = FakeSocket(b"A" * 511 + b"\r\n")
        client = APRSISReadOnlyClient("W6ABC", connector=lambda *_: sock).connect()
        with self.assertRaisesRegex(ValueError, "512 bytes"):
            list(client.iter_lines())
        client.close()

        sock = FakeSocket(b"unterminated")
        client = APRSISReadOnlyClient("W6ABC", connector=lambda *_: sock).connect()
        with self.assertRaisesRegex(ValueError, "mid-line"):
            list(client.iter_lines())
        client.close()

    def test_idle_feed_yields_poll_sentinel_then_resumes(self):
        sock = FakeSocket(b"# ready\r\n")
        sock.idle_once = True
        client = APRSISReadOnlyClient("W6ABC", connector=lambda *_: sock).connect()
        lines = client.iter_lines()
        self.assertIsNone(next(lines))
        self.assertEqual(next(lines), b"# ready\r\n")
        client.close()


if __name__ == "__main__":
    unittest.main()
