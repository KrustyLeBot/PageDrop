import os
import sys

import uvicorn

from .app import create_app
from .config import ConfigError, from_env


def main() -> None:
    try:
        config = from_env()
    except ConfigError as error:
        print(f"pagedrop: {error}", file=sys.stderr, flush=True)
        sys.exit(2)
    print(f"pagedrop: serving {config.data}, login from {config.htpasswd}", flush=True)
    # proxy_headers off: the app reads CF-Connecting-IP / X-Forwarded-* itself, only from trusted peers
    uvicorn.run(create_app(config), host="0.0.0.0", port=int(os.environ.get("PAGEDROP_PORT", "8080")),
                proxy_headers=False, server_header=False, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
