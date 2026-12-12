"""Apply complete pending CSV files on behalf of the calling process."""

import json
import os
import sys


def main():
    for line in sys.stdin:
        pending_path, destination = json.loads(line)
        try:
            os.replace(pending_path, destination)
        except OSError as error:
            print(json.dumps({"errno": error.errno, "message": str(error)}), flush=True)
        else:
            print("null", flush=True)


if __name__ == "__main__":
    main()
