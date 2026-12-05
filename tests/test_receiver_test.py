# receiver_test.py
import socket
import json

HOST = "0.0.0.0"
PORT = 8765

with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((HOST, PORT))
    s.listen(1)
    print(f"listening on {HOST}:{PORT}")

    conn, addr = s.accept()
    print("connected:", addr)

    with conn, conn.makefile("r", encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            print(obj.get("group"), obj.get("data"))