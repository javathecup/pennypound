"""`python -m app ...` is the same as the `pennypound` command."""
import sys

from .cli import main

sys.exit(main())
