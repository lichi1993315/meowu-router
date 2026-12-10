"""The shared board listener keeps serving while a client stops sending data."""

import http.client
import json
import socket
import threading

import pytest

from developer_admin import AdminServer, Handler


@pytest.mark.parametrize("partial_request", [
    b"GET /theater HTTP/1.1\r\nHost: localhost\r\n",
    b"POST /login HTTP/1.1\r\nHost: localhost\r\nContent-Length: 20\r\n\r\nusername=",
], ids=["header", "body"])
def test_stalled_connection_times_out_without_blocking_boards(tmp_path, monkeypatch, partial_request):
    credentials = tmp_path / "credentials.json"
    credentials.write_text(json.dumps({"username": "tester", "password": "test-passphrase", "secret": "s" * 32}))
    monkeypatch.setenv("BUG_ADMIN_CREDENTIALS", str(credentials))
    accepted = threading.Event()

    class TestServer(AdminServer):
        request_timeout = 2.0

        def get_request(self):
            request = super().get_request()
            accepted.set()
            return request

    with TestServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with socket.create_connection(server.server_address, timeout=4) as stalled:
                stalled.sendall(partial_request)
                assert accepted.wait(timeout=1)
                for path, status in (("/theater", 200), ("/bugs", 303)):
                    client = http.client.HTTPConnection(*server.server_address, timeout=1)
                    try:
                        client.request("GET", path)
                        with client.getresponse() as response:
                            assert response.status == status
                            response.read()
                    finally:
                        client.close()
                assert stalled.recv(1) == b""
        finally:
            server.shutdown()
            worker.join(timeout=5)
