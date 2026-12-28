# colors3.py

ANSI true-colour output helpers for Python console programs running in Windows terminals that support ANSI escape sequences.

## Usage

Import the helpers directly from the module:

```python
from colors3 import c_green, c_red, gradient

c_green("Completed", end="\n")
c_red("Something went wrong", end="\n")
gradient("My utility")
```

Available named helpers are `c_red`, `c_green`, `c_cyan`, `c_yellow`, `c_gray`, `c_white`, `c_magenta`, and `c_light_gray`. Each accepts a `message` and an `end` argument, like `print`.

## Platform

This module uses the Windows console API and is intended for Windows, not macOS or Linux. Use a terminal with ANSI escape-sequence support.
