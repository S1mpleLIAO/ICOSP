"""Local fixed-function container broker client. The worker has no Docker access."""
import json
import socket


def request(action, **fields):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(75)
        client.connect("/run/icosp-container.sock")
        client.sendall(json.dumps({"action": action, **fields}).encode() + b"\n")
        with client.makefile("rb") as stream:
            reply = json.loads(stream.readline(8192))
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply["data"]
