"""
Shim entrypoint for the LiveKit voice-test agent worker.

Some deployments (e.g. systemd unit `livekit-agent.service`) expect an `agent.py`
at the repository root. The actual worker implementation lives in
`services/agent.py`.
"""

import runpy


if __name__ == "__main__":
    runpy.run_module("services.agent", run_name="__main__")

