"""``enzo-server`` entry point: run the gateway with uvicorn."""

import sys

import uvicorn

from enzo import gateway_token, logs
from enzo.accounts.vault import generate_key
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.paths import state_dir


def main() -> None:
    if "--new-vault-key" in sys.argv:
        # A fresh key for the encrypted vault; store it as ENZO_VAULT_KEY, never in the repo.
        print(generate_key())
        return
    # The same token as an installed gateway (``enzo token`` prints it): never one open to every
    # program on the computer.
    settings = Settings(api_token=gateway_token.serving_token(state_dir()))
    logs.configure()  # a developer's gateway: the same JSON lines, on stderr (#48)
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_config=None)


if __name__ == "__main__":
    main()
