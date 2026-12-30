"""GPUbnb Agent: local GPU inventory and signed control plane client."""

__version__ = "0.6.6"

# Install the high-throughput Developer Workspace transport before the CLI imports
# workspace_gateway. The v2 supervisor subclasses the hardened lifecycle code and
# only replaces the latency-sensitive tunnel loop; all container/mining safety
# invariants remain owned by workspace_gateway.py.
from .workspace_gateway_v2 import install as _install_workspace_gateway_v2

_install_workspace_gateway_v2()
del _install_workspace_gateway_v2

# Apply the live browser-frame compatibility fix after v2. This keeps all v2
# transport behavior while preventing malformed text/binary metadata from forcing
# an unsafe UTF-8 decode that tears down VS Code channels.
from .workspace_gateway_v3 import install as _install_workspace_gateway_v3

_install_workspace_gateway_v3()
del _install_workspace_gateway_v3

# Mirror the API's 10 MiB HTTP request-body invariant on the Host and reject
# malformed control-plane Base64 before it reaches the HTTP worker queue.
from .workspace_gateway_v4 import install as _install_workspace_gateway_v4

_install_workspace_gateway_v4()
del _install_workspace_gateway_v4

# Add resource-scoped rental preemption after all transport/security layers. v5
# only replaces GPU ownership/lifecycle hooks: HTTP, WebSocket and QUIC behavior
# continues to come from the already-qualified v4/v3/v2 stack.
from .workspace_gateway_v5 import install as _install_workspace_gateway_v5

_install_workspace_gateway_v5()
del _install_workspace_gateway_v5

# Older qualified builds could leave a local QUARANTINED rental claim after the
# server had legitimately retired that lease. Recover only when a newly fetched
# authority carries a strictly newer fence and a fresh physical GPU quiescence
# proof succeeds; every ambiguous case remains fail-closed.
from .rental_claim_recovery import install as _install_rental_claim_recovery

_install_rental_claim_recovery()
del _install_rental_claim_recovery

# Keep local code-server WebSocket opens off the control-message loop. A slow
# Management channel must not head-of-line block ExtensionHost/reconnect opens or
# browser frames; v6 preserves ordering with a bounded per-channel pending buffer.
from .workspace_gateway_v6 import install as _install_workspace_gateway_v6

_install_workspace_gateway_v6()
del _install_workspace_gateway_v6

# Physical beta.84 isolated the remaining reconnect loop to legacy ws_send
# commands whose binary opcode metadata can be absent even though local opens and
# signed ACKs are fast. v7 adds an explicit protocol version and a narrow,
# code-server-only compatibility rule while retaining fail-closed behavior for
# every ambiguous or modern malformed message.
from .workspace_gateway_v7 import install as _install_workspace_gateway_v7

_install_workspace_gateway_v7()
del _install_workspace_gateway_v7

# Whole-GPU virtual machine sessions (Workspace vm-gpu, profile kvm-vfio): the card
# is bound to vfio-pci and given to one QEMU/KVM VM; the renter's screen is a
# loopback noVNC bridge reached through the same relay. Every container Workspace
# keeps the v7 behaviour unchanged.
from .workspace_gateway_v8 import install as _install_workspace_gateway_v8

_install_workspace_gateway_v8()
del _install_workspace_gateway_v8

# Live pictures waited for the answer of one signed request per batch. v9 keeps one
# signed connection open for them; the requests of v2 remain when it is missing.
from .workspace_gateway_v9 import install as _install_workspace_gateway_v9

_install_workspace_gateway_v9()
del _install_workspace_gateway_v9
