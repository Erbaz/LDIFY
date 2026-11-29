"""Interactive shell: record, review, approve and replay in one terminal.

    python -m workflow_scriber.shell

The ``watch``, ``extract`` and ``replay`` commands still work on their own; this
package only drives them.
"""

from .app import main

__all__ = ["main"]