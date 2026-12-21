import socket
import unittest

from run import HOST, create_server


class LocalServerTests(unittest.TestCase):
    def test_server_binds_to_loopback_on_available_port(self):
        with socket.socket() as probe:
            probe.bind((HOST, 0))
            available_port = probe.getsockname()[1]
        application = lambda environ, start_response: (start_response("200 OK", [("Content-Type", "text/plain")]) or [b"ok"])
        with create_server(application, preferred_port=available_port) as server:
            self.assertEqual(server.server_address, (HOST, available_port))


if __name__ == "__main__":
    unittest.main()
