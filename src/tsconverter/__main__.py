"""``python -m tsconverter`` 的入口。

沒有參數時開 GUI；有參數時就當成 CLI 用，這樣使用者不必記兩個指令。
"""

from __future__ import annotations

import sys


def main() -> int:
    if len(sys.argv) > 1:
        from .cli import main as cli_main

        return cli_main()

    from .gui.app import main as gui_main

    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
