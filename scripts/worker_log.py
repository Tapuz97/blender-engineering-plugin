"""Capture a detached Blender process's merged terminal stream until pipe EOF."""
from pathlib import Path
import struct
import sys

from headless_session import file_lock


BLOCK_SIZE = 64 * 1024
SEQUENCE = struct.Struct('<Q')


def collect(directory, token, stream):
    # Alternate two bounded files. Windows readers can keep either open while
    # we append or roll over without renaming or unlinking their open handle.
    generation = 0
    while True:
        chunk = stream.read1(8192)
        if not chunk:
            return
        remaining = BLOCK_SIZE
        with (directory / f'{token}.terminal.{generation % 2}').open('wb', buffering=0) as output:
            output.write(SEQUENCE.pack(generation))
            while True:
                take = min(remaining, len(chunk))
                output.write(chunk[:take])
                remaining -= take
                if remaining == 0:
                    break
                chunk = stream.read1(min(8192, remaining))
                if not chunk:
                    return
        generation += 1


def read_terminal_log(directory, token):
    """Return the latest 64–128 KiB in original order, decoded for Tk."""
    blocks = []
    for index in (0, 1):
        try:
            data = (directory / f'{token}.terminal.{index}').read_bytes()
        except OSError:
            continue
        if len(data) >= SEQUENCE.size:
            blocks.append((SEQUENCE.unpack_from(data)[0], data[SEQUENCE.size:]))
    blocks.sort()
    raw = b''.join(data for _, data in blocks)
    return raw.decode('utf-8', errors='replace').replace('\r\n', '\n').replace('\r', '\n').replace('\0', '')


if __name__ == '__main__':
    directory = Path(sys.argv[1])
    token = sys.argv[2]
    with file_lock(directory / f'{token}.terminal.lease'):
        try:
            collect(directory, token, sys.stdin.buffer)
        except OSError:
            # Full cache or missing write permission must not block Blender on
            # a full pipe. Keep consuming the stream without retaining it.
            while sys.stdin.buffer.read1(8192):
                pass
