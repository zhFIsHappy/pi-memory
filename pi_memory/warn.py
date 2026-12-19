import sys


def skipped(path, error: Exception) -> None:
    print("Skipped a file that cannot be read: %s (%s: %s)" % (path, type(error).__name__, error), file=sys.stderr)
