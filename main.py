#!/usr/bin/env python3
"""Prince of Persia (1989) -- game entry point.

Press the green Run button in PyCharm on the ``main`` configuration (it points
at this file), or run it from the terminal:

    python main.py

Right now this plays the whole opening and then level 1 (title -> prologue
cutscene -> credits -> level 1); ``--phase`` picks a single screen.

Extra options can be passed through PyCharm's *Run/Debug Configurations ->
Parameters* field, e.g. ``--speed 4`` or ``--phase title``. See ``intro.py``.
"""
from intro import main

if __name__ == "__main__":
    main()
