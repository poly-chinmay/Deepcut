#!/bin/sh
# Starts the Deepcut server on a Mac or Linux.
cd "$(dirname "$0")" || exit 1
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
  echo "Deepcut needs Python 3.9 or newer. Install it from https://www.python.org/downloads/ and run this again." >&2
  exit 1
fi
exec python3 server/server.py
