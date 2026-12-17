"""NFCLI child process. One Python interpreter per browser session."""

import builtins
import signal
import sys
from uuid import uuid4

from picle import App

from norfab.clients.nfcli_shell import nfcli_shell_client as cli
from norfab.core.nfapi import NorFab


class BrowserShell(App):
    def do_shell(self, line: str) -> None:
        """Keep PICLE's local operating-system command outside NFWeb."""
        self.write_error("Host shell commands are disabled in NFWeb")


def main() -> None:
    inventory, base_dir, broker = sys.argv[1:]
    nf = NorFab(
        inventory=inventory, base_dir=base_dir, run_broker=False, run_workers=False
    )
    signal.signal(signal.SIGINT, signal.default_int_handler)
    client = nf.make_client(broker_endpoint=broker, name=f"nfweb-cli-{uuid4().hex}")
    cli.NFCLIENT = builtins.NFCLIENT = client
    cli.NorFabShell.PicleConfig.history_file = None
    try:
        shell = BrowserShell(cli.NorFabShell)
        cli.mount_shell_plugins(shell, nf.inventory)
        while True:
            try:
                shell.start()
                break
            except KeyboardInterrupt:
                print("^C")
    finally:
        client.destroy()


if __name__ == "__main__":
    main()
