
import argparse
import json
import socket
from pathlib import Path

if __package__:
    from .telemetry import LOG_PATH, decode_sample
else:
    from telemetry import LOG_PATH, decode_sample


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--bind",
        required=True,
        help="Laptop Ethernet IP"
    )

    parser.add_argument(
        "--port",
        type=int,
        default=8765
    )

    parser.add_argument(
        "--output",
        default=LOG_PATH
    )

    args = parser.parse_args()

    output_path = Path(args.output)

    server = socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM
    )

    server.setsockopt(
        socket.SOL_SOCKET,
        socket.SO_REUSEADDR,
        1
    )

    server.bind((args.bind, args.port))

    server.listen(5)

    print("Monitoring receiver started.")
    print("Listening:", args.bind, args.port)
    print("Saving to:", output_path.resolve())

    with output_path.open(
        "a",
        encoding="utf-8",
        buffering=1
    ) as output:

        while True:

            conn, address = server.accept()

            print("\nServer connected:", address)

            with conn:

                reader = conn.makefile(
                    "r",
                    encoding="utf-8"
                )

                for line in reader:

                    try:

                        data, _ = decode_sample(line)

                        # Save raw JSON data.
                        output.write(
                            json.dumps(
                                data,
                                ensure_ascii=False
                            ) + "\n"
                        )

                        cpu = data.get("cpu", {})

                        memory = data.get("memory", {})

                        gpus = data.get("gpus", [])

                        print(
                            f"\n[{data.get('timestamp')}]"
                        )

                        print(
                            f"CPU: {cpu.get('usage_percent')}% | "
                            f"Power: {cpu.get('package_power_w')} W | "
                            f"Temperature: {cpu.get('temperature_c')} C"
                        )

                        print(
                            f"Memory: {memory.get('used_gib')} / "
                            f"{memory.get('total_gib')} GiB"
                        )

                        for gpu in gpus:

                            print(
                                f"GPU {gpu['gpu_index']}: "
                                f"{gpu.get('gpu_utilization_percent')}% | "
                                f"Power: {gpu.get('gpu_power_w')} W | "
                                f"Temperature: "
                                f"{gpu.get('gpu_temperature_c')} C | "
                                f"VRAM: {gpu.get('vram_used_mib')} MiB"
                            )

                    except (TypeError, ValueError):
                        print("Invalid telemetry record received.")

                    except Exception as e:
                        print("Processing error:", e)


if __name__ == "__main__":
    main()
