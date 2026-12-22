"""pytest plugin: laboratory block creation may take 5 minutes on a slow disk; every other call keeps its own limit."""
import tests.basicswap.test_xmr as harness

_callrpc = harness.callrpc


def callrpc(rpc_port, auth, method, *args, **kwargs):
    if method == "generatetoaddress":
        kwargs["timeout"] = 300
    return _callrpc(rpc_port, auth, method, *args, **kwargs)


harness.callrpc = callrpc
