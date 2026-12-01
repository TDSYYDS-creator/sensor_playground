"""Read complete samples from the server receiver's append-only log."""
from Servers.telemetry import decode_sample


def read_samples(path, limit=1):
    byte_limit = 64 * 1024 if limit == 1 else 2 * 1024 * 1024
    with path.open("rb") as stream:
        start = max(0, stream.seek(0, 2) - byte_limit)
        if start:
            stream.seek(start - 1)
            if stream.read(1) != b"\n":
                stream.readline()
        else:
            stream.seek(0)
        lines = stream.read(byte_limit).splitlines(keepends=True)

    samples = []
    for line in reversed(lines):
        if not line.endswith(b"\n"):
            continue
        try:
            sample, timestamp = decode_sample(line)
        except (TypeError, ValueError, OverflowError):
            continue
        samples.append({"timestamp": timestamp.timestamp() * 1000, "sample": sample})
        if len(samples) == limit:
            break
    return list(reversed(samples))
