import socket
import unittest
from unittest import mock

import steady_dns


class SteadyDns(unittest.TestCase):
    def setUp(self):
        steady_dns._known.clear()
        self.answers = []

        def system(*_args, **_options):
            value = self.answers.pop(0)
            if isinstance(value, Exception):
                raise value
            return value
        patch = mock.patch.object(steady_dns, "_system", system)
        patch.start()
        self.addCleanup(patch.stop)
        self.direct = mock.patch.object(steady_dns, "ask", lambda _host: [])
        self.direct.start()
        self.addCleanup(mock.patch.stopall)

    def test_a_lost_request_is_sent_again(self):
        self.answers = [socket.gaierror(socket.EAI_AGAIN, "lost")] * 3 + [["address"]]
        self.assertEqual(steady_dns.resolve("a.example", 443, pause=0), ["address"])

    def test_the_last_address_serves_during_an_outage_but_not_for_another_name(self):
        lost = socket.gaierror(socket.EAI_AGAIN, "lost")
        self.answers = [["address"], lost]
        steady_dns.resolve("a.example", 443)
        self.assertEqual(steady_dns.resolve("a.example", 443), ["address"])
        self.answers = [lost] * 4
        with self.assertRaises(socket.gaierror):
            steady_dns.resolve("b.example", 443, pause=0)
        with mock.patch.object(steady_dns, "KEEP", -1), self.assertRaises(socket.gaierror):
            self.answers = [lost] * 4
            steady_dns.resolve("a.example", 443, pause=0)

    def test_an_unknown_name_is_not_tried_again(self):
        self.answers = [socket.gaierror(socket.EAI_NONAME, "unknown"), ["never"]]
        with self.assertRaises(socket.gaierror):
            steady_dns.resolve("c.example", 443, pause=0)
        self.assertEqual(self.answers, [["never"]])

    def test_the_public_resolvers_answer_when_the_system_does_not(self):
        self.answers = [socket.gaierror(socket.EAI_AGAIN, "lost"), ["address"]]
        with mock.patch.object(steady_dns, "ask", lambda _host: ["192.0.2.7"]):
            self.assertEqual(steady_dns.resolve("a.example", 443, pause=0), ["address"])

    def test_only_a_whole_answer_to_our_question_is_read(self):
        head = b"ab\x81\x80\0\1\0\2" + bytes(4) + b"\1a\7example\0\0\1\0\1"
        alias = b"\xc0\x0c\0\5\0\1" + bytes(4) + b"\0\2\xc0\x0e"
        address = b"\xc0\x0c\0\1\0\1" + bytes(4) + b"\0\4\xc0\0\2\7"
        good = head + alias + address
        self.assertEqual(steady_dns.addresses(good, b"ab"), ["192.0.2.7"])
        self.assertEqual(steady_dns.addresses(good, b"xx"), [])
        for size in range(len(good)):
            self.assertEqual(steady_dns.addresses(good[:size], b"ab"), [])


if __name__ == "__main__":
    unittest.main()
