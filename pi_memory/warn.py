import sys


def skipped(path, error: Exception) -> None:
    print("跳过读不了的文件：%s（%s: %s）" % (path, type(error).__name__, error), file=sys.stderr)
