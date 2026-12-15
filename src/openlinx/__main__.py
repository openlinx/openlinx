"""Run the console app when the package is invoked with `python -m`."""

import sys

from openlinx.cli.app import build_app

if __name__ == "__main__":
    app = build_app()
    if sys.argv[2:3] == ["--_run-detached"]:
        from openlinx.services.detach import read_handover

        handover = read_handover(sys.argv[1:])
        if handover is not None:
            app(
                args=handover.command_argv[1:],
                prog_name=handover.command_argv[0],
                background=handover,
            )
    app()
