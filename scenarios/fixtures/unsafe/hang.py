"""hang fixture: never returns, like a stuck compile or a Backline round whose reply never comes.
Run it with a timeout (`--timeout 5`)."""
import time

NAME = "hang"
PLACEMENT = {"device": "null.qubit", "wires": 1}


def program(dev):
    time.sleep(3600)
