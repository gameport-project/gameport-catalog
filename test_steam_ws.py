import json
import unittest
from unittest import mock

import steam_ws


class ServersTest(unittest.TestCase):
    def _servers(self, listed):
        answer = mock.MagicMock()
        answer.__enter__.return_value.read.return_value = json.dumps({"response": {"serverlist": listed}}).encode()
        with mock.patch("urllib.request.urlopen", return_value=answer):
            return steam_ws.servers()

    def test_the_websocket_servers_are_read_with_their_ports(self):
        listed = [{"endpoint": "a.example:443", "type": "websockets"}, {"endpoint": "b.example:27018", "type": "websockets"}]
        self.assertEqual({("a.example", 443), ("b.example", 27018)}, set(self._servers(listed)))

    def test_a_tcp_server_and_an_unreadable_line_are_left_out(self):
        listed = [{"endpoint": "1.2.3.4:27017", "type": "netfilter"}, {"endpoint": "nonsense"}, {}]
        self.assertEqual([], self._servers(listed))


class ClientTest(unittest.TestCase):
    def test_the_channel_is_secured_as_soon_as_the_websocket_is_open(self):
        client = steam_ws.SteamClient()
        with mock.patch.object(steam_ws, "servers", return_value=[("dead.example", 443), ("alive.example", 443)]), \
             mock.patch.object(client.connection, "connect", side_effect=[False, True]), \
             mock.patch.object(client, "_recv_messages"):
            self.assertTrue(client.connect())
        self.assertTrue(client.channel_secured)
        self.assertEqual(("alive.example", 443), client.current_server_addr)

    def test_no_server_that_opens_is_no_connection(self):
        client = steam_ws.SteamClient()
        with mock.patch.object(steam_ws, "servers", return_value=[("dead.example", 443)]), \
             mock.patch.object(client.connection, "connect", return_value=False):
            self.assertFalse(client.connect())
        self.assertFalse(client.channel_secured)


if __name__ == "__main__":
    unittest.main()
