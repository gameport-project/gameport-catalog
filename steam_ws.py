"""An anonymous Steam session over a WebSocket.

The `steam` package connects over TCP only, and Steam has stopped serving TCP clients: its directory lists WebSocket servers, and the TCP ones refuse the logon
(TryAnotherCM, ServiceUnavailable). The protocol above the connection is the same, one message for each binary frame, with TLS in the place of Steam's own
encryption handshake, so only the connection is replaced here and everything else stays the package's.
"""
import json
import logging
import random
import urllib.request

import gevent
import websocket
from gevent import event, queue
from steam.client import SteamClient as TcpSteamClient

DIRECTORY = "https://api.steampowered.com/ISteamDirectory/GetCMListForConnect/v1/?cellid=0&cmtype=websockets"
logger = logging.getLogger("steam_ws")


def servers():
    """The (host, port) of the WebSocket servers Steam lists now, in a random order, so that two tries do not ask the same one."""
    with urllib.request.urlopen(DIRECTORY, timeout=20) as answer:
        listed = json.load(answer)["response"].get("serverlist", [])
    found = []
    for server in listed:
        host, _, port = str(server.get("endpoint", "")).rpartition(":")
        if host and port.isdigit() and server.get("type", "websockets") == "websockets":
            found.append((host, int(port)))
    random.shuffle(found)
    return found


class WebSocketConnection:
    """What the package's client asks of its connection: connect, disconnect, put_message, and iterating over the messages received."""

    def __init__(self):
        self.socket = None
        self.server_addr = None
        self.event_connected = event.Event()
        self.recv_queue = queue.Queue()
        self._reader = None

    @property
    def local_address(self):
        return self.socket.sock.getsockname()[0]

    def connect(self, server_addr):
        host, port = server_addr
        try:
            self.socket = websocket.create_connection(f"wss://{host}:{port}/cmsocket/", timeout=15, enable_multithread=True)
            self.socket.settimeout(None)
        except Exception as error:
            logger.debug("no connection to %s: %s", host, error)
            return False
        self.server_addr = server_addr
        self.recv_queue = queue.Queue()
        self.event_connected.set()
        self._reader = gevent.spawn(self._read)
        return True

    def _read(self):
        try:
            while True:
                message = self.socket.recv()
                if not message:
                    break
                if isinstance(message, bytes):
                    self.recv_queue.put(message)
        except Exception as error:
            logger.debug("connection to %s ended: %s", self.server_addr, error)
        self._reader = None
        self.disconnect()

    def put_message(self, message):
        try:
            self.socket.send_binary(message)
        except Exception as error:
            logger.debug("could not send: %s", error)
            gevent.spawn(self.disconnect)

    def disconnect(self):
        if not self.event_connected.is_set():
            return
        self.event_connected.clear()
        self.server_addr = None
        reader, self._reader = self._reader, None
        if reader is not None and reader is not gevent.getcurrent():
            reader.kill(block=False)
        try:
            self.socket.close(timeout=2)
        except Exception:
            pass
        self.recv_queue.put(StopIteration)

    def __iter__(self):
        return self.recv_queue


class SteamClient(TcpSteamClient):
    def __init__(self):
        super().__init__()
        self.connection = WebSocketConnection()
        self.auto_discovery = False

    def connect(self, *args, **kwargs):
        if self.connected:
            return True
        for server in servers():
            if self.connection.connect(server):
                break
        else:
            return False
        self.current_server_addr = server
        self.connected = True
        self.emit(self.EVENT_CONNECTED)
        self._recv_loop = gevent.spawn(self._recv_messages)
        # TLS has already secured the channel: there is no handshake of Steam's own to wait for.
        self.channel_secured = True
        self.emit(self.EVENT_CHANNEL_SECURED)
        return True

    def _handle_cm_list(self, msg):
        # The list a server gives after the logon is the TCP one: the servers are asked of the directory instead.
        pass
