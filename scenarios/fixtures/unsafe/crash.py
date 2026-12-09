"""crash fixture: aborts its process while building the program, like a native fault inside Catalyst
or a decoder would. Only ever run it with isolation (`--isolate`); in-process it takes the caller down."""
import os

NAME = "crash"
PLACEMENT = {"device": "null.qubit", "wires": 1}


def program(dev):
    os.abort()  # SIGABRT, as a C++ assertion or std::terminate would
