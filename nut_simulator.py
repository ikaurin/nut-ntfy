#!/usr/bin/env python3
"""Minimal NUT upsd simulator for testing nut-ntfy.

Usage:
    python3 nut_simulator.py                # listen on 0.0.0.0:3493
    python3 nut_simulator.py --port 12345   # custom port
    
Press Enter in the simulator terminal to cycle through UPS states:
    OL → OB → OB+LB → OL → ...
"""

import argparse
import socket
import threading

CYCLES = [
    {'ups.status': 'OL', 'battery.charge': '100', 'battery.runtime': '3600', 'ups.load': '35'},
    {'ups.status': 'OB', 'battery.charge': '92', 'battery.runtime': '2400', 'ups.load': '35'},
    {'ups.status': 'OB', 'battery.charge': '22', 'battery.runtime': '600', 'ups.load': '38'},
    {'ups.status': 'OB LB', 'battery.charge': '15', 'battery.runtime': '300', 'ups.load': '40'},
    {'ups.status': 'OB LB', 'battery.charge': '8', 'battery.runtime': '120', 'ups.load': '42'},
    {'ups.status': 'OL', 'battery.charge': '85', 'battery.runtime': '3600', 'ups.load': '32'},
]

state = CYCLES[0]
users = {}


def handle_client(conn, addr):
    global state
    username = None
    authenticated = not users  # if no users set, skip auth
    try:
        conn.sendall(b'Welcome to nut-simulator\n')
        with conn.makefile('r', encoding='utf-8', errors='replace') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue

                if line.startswith('USERNAME '):
                    username = line.split(' ', 1)[1]
                    if username in users:
                        conn.sendall(b'OK\n')
                    else:
                        conn.sendall(b'ERR UNKNOWN-USERNAME\n')
                elif line.startswith('PASSWORD '):
                    pwd = line.split(' ', 1)[1]
                    if username and users.get(username) == pwd:
                        authenticated = True
                        conn.sendall(b'OK\n')
                    else:
                        conn.sendall(b'ERR ACCESS-DENIED\n')
                elif line == 'LIST UPS':
                    if not authenticated:
                        conn.sendall(b'ERR ACCESS-DENIED\n')
                        continue
                    conn.sendall(b'BEGIN LIST UPS\n')
                    conn.sendall(b'UPS sim-ups "Simulated UPS"\n')
                    conn.sendall(b'END LIST UPS\n')
                elif line.startswith('GET VAR '):
                    if not authenticated:
                        conn.sendall(b'ERR ACCESS-DENIED\n')
                        continue
                    parts = line.split(' ')
                    if len(parts) >= 4:
                        var = parts[3]
                        val = state.get(var, '0')
                        conn.sendall(f'VAR sim-ups {var} "{val}"\n'.encode())
                    else:
                        conn.sendall(b'ERR INVALID-ARGUMENT\n')
                elif line == 'LOGOUT' or line.startswith('LOGOUT '):
                    conn.sendall(b'OK Goodbye\n')
                    break
                else:
                    conn.sendall(b'ERR UNKNOWN-COMMAND\n')
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description='NUT upsd simulator')
    parser.add_argument('--port', type=int, default=3493, help='TCP port (default: 3493)')
    parser.add_argument('--host', default='0.0.0.0', help='Bind address (default: 0.0.0.0)')
    parser.add_argument('--user', action='append', help='Username:password pair (repeatable)')
    args = parser.parse_args()

    if args.user:
        for pair in args.user:
            u, p = pair.split(':', 1)
            users[u] = p

    global state
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((args.host, args.port))
    server.listen(5)
    print(f'NUT simulator listening on {args.host}:{args.port}')
    print(f'Current state: {state["ups.status"]} | charge: {state["battery.charge"]}%')
    print('Press Enter to cycle state, Ctrl+C to quit')

    # accept connections in background
    def accept_loop():
        while True:
            try:
                conn, addr = server.accept()
                t = threading.Thread(target=handle_client, args=(conn, addr), daemon=True)
                t.start()
            except Exception:
                break

    accept_thread = threading.Thread(target=accept_loop, daemon=True)
    accept_thread.start()

    idx = 0
    try:
        while True:
            input()
            idx = (idx + 1) % len(CYCLES)
            state = CYCLES[idx]
            print(f'→ {state["ups.status"]} | charge: {state["battery.charge"]}% | '
                  f'runtime: {state["battery.runtime"]}s | load: {state["ups.load"]}%')
    except (KeyboardInterrupt, EOFError):
        print('\nShutting down')
    finally:
        server.close()


if __name__ == '__main__':
    main()
