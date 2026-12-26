"""Command line.

    python -m voiceumb.bridge                              run the bridge, in its container (Dockerfile); its settings come
                                                           from environment variables: .env.example
    python -m voiceumb.bridge.check ALIAS [--toggle-read]  preflight check of one user (docs/bridge/setup.md, step 7)
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading

from voiceumb.bridge.config import ConfigError, load_config
from voiceumb.bridge.cuc import CucClient
from voiceumb.bridge.cuni import Subscriber
from voiceumb.bridge.hook import MtaHook
from voiceumb.bridge.httpc import HttpClient
from voiceumb.bridge.jmap import JmapClient
from voiceumb.bridge.store import Store
from voiceumb.bridge.sync import Bridge
from voiceumb.bridge.web import build_server

log = logging.getLogger("voiceumb")


def main() -> int:
    try:
        config = load_config(dict(os.environ))
    except ConfigError as err:
        print(f"configuration error: {err}", file=sys.stderr)
        return 2

    logging.basicConfig(
        level=config.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    cuc = CucClient(
        config.cuc_url,
        config.cuc_user,
        config.cuc_password,
        HttpClient(config.cuc_verify_tls, config.cuc_ca_file),
    )
    mail = JmapClient(
        config.stalwart_url,
        config.stalwart_api_key,
        HttpClient(config.stalwart_verify_tls, config.stalwart_ca_file),
    )
    store = Store(config.db_path)
    bridge = Bridge(config, cuc, mail, store)
    server = build_server(config, bridge, MtaHook(config, cuc))

    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: bridge.shutdown())

    threading.Thread(target=server.serve_forever, name="web", daemon=True).start()
    if config.cuni_callback_url:
        Subscriber(config, cuc, bridge, bridge.stopping).start()

    log.info("listening on port %d", config.listen_port)
    bridge.run_forever()
    server.shutdown()
    store.close()
    return 0
