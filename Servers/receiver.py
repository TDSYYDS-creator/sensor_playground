"""Persistent TCP JSONL receiver for the server telemetry link."""

import argparse
import json
import logging
from pathlib import Path
import select
import socket
import time

if __package__:
    from .grouped_telemetry import GroupedTelemetry
    from .telemetry import LOG_PATH, decode_sample
else:
    from grouped_telemetry import GroupedTelemetry
    from telemetry import LOG_PATH, decode_sample


MAX_LINE_BYTES = 256 * 1024
IDLE_TIMEOUT = 90   # 超过这个时间没有收到消息，就认为发送端断开
SNAPSHOT_INTERVAL = 1
logger = logging.getLogger(__name__)


def write_sample(output, sample):
    output.write(json.dumps(sample, ensure_ascii=False, allow_nan=False) + "\n")
    output.flush()


def receive_connection(connection, output, max_age):
    grouped = GroupedTelemetry()
    pending = b""
    last_received = time.monotonic()
    publish_at = None
    while True:
        now = time.monotonic()
        if publish_at is not None and now >= publish_at:
            write_sample(output, grouped.snapshot(max_age))
            publish_at = None
        deadline = last_received + IDLE_TIMEOUT
        if publish_at is not None:
            deadline = min(deadline, publish_at)
        if now >= last_received + IDLE_TIMEOUT:
            raise TimeoutError("Sender stopped transmitting")
        readable, _, _ = select.select([connection], [], [], max(0, deadline - now))
        if not readable:
            continue
        chunk = connection.recv(65536)
        if not chunk:
            if publish_at is not None:
                write_sample(output, grouped.snapshot(max_age))
            return
        last_received = time.monotonic()
        *lines, pending = (pending + chunk).split(b"\n")
        if len(pending) > MAX_LINE_BYTES:
            raise ValueError("Telemetry line exceeds size limit")
        for line in lines:
            if len(line) > MAX_LINE_BYTES:
                logger.warning("Ignoring oversized telemetry line")
                continue
            try:
                message = json.loads(line.decode("utf-8"))
                if not isinstance(message, dict):
                    raise ValueError("Telemetry must be a JSON object")
                if "group" in message:
                    if grouped.update(message) and publish_at is None:
                        publish_at = last_received + SNAPSHOT_INTERVAL
                else:
                    sample, _ = decode_sample(line)
                    write_sample(output, sample)
            except (ValueError, TypeError, OverflowError, RecursionError) as exc:
                logger.warning("Ignoring invalid telemetry: %s", exc)


def serve(bind, port, allowed_source, output_path, max_age):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((bind, port))
        listener.listen(5)
        with output_path.open("a", encoding="utf-8") as output:
            logger.info("Listening on %s:%d, saving to %s", bind, port, output_path)
            while True:
                connection, address = listener.accept()
                with connection:
                    if allowed_source and address[0] != allowed_source:
                        logger.warning("Rejected sender %s", address[0])
                        continue
                    logger.info("Sender connected from %s", address[0])
                    try:
                        receive_connection(connection, output, max_age)
                    except (ConnectionError, TimeoutError, ValueError) as exc:
                        logger.warning("Sender disconnected: %s", exc)
                    else:
                        logger.info("Sender disconnected")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--allow-source")
    parser.add_argument("--output", type=Path, default=LOG_PATH)
    parser.add_argument("--max-age", type=float, default=60)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        serve(args.bind, args.port, args.allow_source, args.output, args.max_age)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
