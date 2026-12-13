#!/usr/bin/env python3
"""Prince of Persia (1989) -- game entry point.

Press the green Run button in PyCharm on the ``main`` configuration (it points
at this file), or run it from the terminal:

    python main.py

Right now this plays the opening title animation. As the rest of the game is
built it will be wired in here (title -> prologue cutscene -> level 1).

Extra options can be passed through PyCharm's *Run/Debug Configurations ->
Parameters* field, e.g. ``--speed 4`` or ``--phase title``. See ``intro.py``.
"""
from intro import main

if __name__ == "__main__":
    main()
