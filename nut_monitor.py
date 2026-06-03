#!/usr/bin/env python3
"""Monitor NUT UPS devices and send state change notifications via ntfy."""

import json
import logging
import os
import signal
import socket
import sys
import time

import urllib.request

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
    datefmt='%Y-%m-%dT%H:%M:%S',
)
log = logging.getLogger('nut-ntfy')

NUT_HOST = os.environ.get('NUT_HOST', '')
NUT_PORT = int(os.environ.get('NUT_PORT', '3493'))
NUT_USERNAME = os.environ.get('NUT_USERNAME', '')
NUT_PASSWORD = os.environ.get('NUT_PASSWORD', '')
UPS_NAME = os.environ.get('UPS_NAME', '')
NTFY_SERVER = os.environ.get('NTFY_SERVER', '')
NTFY_TOPIC = os.environ.get('NTFY_TOPIC', '')
NTFY_TOKEN = os.environ.get('NTFY_TOKEN', '')
POLL_INTERVAL = int(os.environ.get('POLL_INTERVAL', '30'))

MISSING = []
if not NUT_HOST:
    MISSING.append('NUT_HOST')
if not NTFY_SERVER:
    MISSING.append('NTFY_SERVER')
if not NTFY_TOPIC:
    MISSING.append('NTFY_TOPIC')
if MISSING:
    log.error('Missing required environment variables: %s', ', '.join(MISSING))
    sys.exit(1)


class NutClient:
    def __init__(self, host, port, username='', password='', ups_name=''):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.ups_name = ups_name

    def _parse_var_value(self, line):
        parts = line.split('"')
        return parts[1] if len(parts) >= 2 else ''

    def _parse_ups_name(self, line):
        parts = line.split()
        return parts[1] if len(parts) >= 2 else ''

    def query(self):
        results = {}
        sock = None
        sockfile = None
        try:
            sock = socket.create_connection((self.host, self.port), timeout=10)
            sockfile = sock.makefile('r', encoding='utf-8', errors='replace')
            sockfile.readline()

            if self.username:
                sock.sendall(f'USERNAME {self.username}\n'.encode())
                line = sockfile.readline().strip()
                if line != 'OK':
                    raise RuntimeError(f'USERNAME failed: {line}')
                sock.sendall(f'PASSWORD {self.password}\n'.encode())
                line = sockfile.readline().strip()
                if line != 'OK':
                    raise RuntimeError(f'PASSWORD failed: {line}')

            sock.sendall(b'LIST UPS\n')
            ups_names = []
            for line in sockfile:
                line = line.strip()
                if line == 'END LIST UPS':
                    break
                if line.startswith('UPS '):
                    name = self._parse_ups_name(line)
                    if name:
                        ups_names.append(name)

            if self.ups_name:
                ups_names = [n for n in ups_names if n == self.ups_name]

            for name in ups_names:
                vars_ = {}
                for var in ('ups.status', 'battery.charge', 'battery.runtime', 'ups.load'):
                    sock.sendall(f'GET VAR {name} {var}\n'.encode())
                    line = sockfile.readline().strip()
                    if line.startswith('VAR '):
                        vars_[var] = self._parse_var_value(line)
                results[name] = vars_

            return results
        finally:
            if sockfile:
                sockfile.close()
            if sock:
                sock.close()


def send_ntfy(server, topic, message, title, priority=3, tags='ups', token=''):
    url = f"{server.rstrip('/')}"
    payload = json.dumps({
        'topic': topic,
        'message': message,
        'title': title,
        'priority': priority,
        'tags': [t.strip() for t in tags.split(',')],
    }).encode('utf-8')
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    req = urllib.request.Request(url, data=payload, headers=headers, method='POST')
    with urllib.request.urlopen(req, timeout=10):
        pass


def parse_status(status_str):
    if not status_str:
        return 'UNKNOWN', False
    parts = status_str.strip().upper().split()
    low_battery = 'LB' in parts
    if 'OB' in parts:
        return 'OB', low_battery
    if 'OL' in parts:
        return 'OL', low_battery
    return status_str, low_battery


def format_runtime(seconds_str):
    try:
        s = int(seconds_str)
        if s <= 0:
            return 'unknown'
        m, s = divmod(s, 60)
        h, m = divmod(m, 60)
        if h > 0:
            return f'{h}h{m:02d}m'
        return f'{m}m{s:02d}s'
    except (ValueError, TypeError):
        return 'unknown'


def main():
    log.info('Starting nut-ntfy monitor')
    log.info('NUT: %s:%d  ntfy: %s/%s  interval: %ds',
             NUT_HOST, NUT_PORT, NTFY_SERVER, NTFY_TOPIC, POLL_INTERVAL)

    running = True

    def shutdown(signum, frame):
        nonlocal running
        log.info('Received signal %s, shutting down', signum)
        running = False

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    client = NutClient(NUT_HOST, NUT_PORT, NUT_USERNAME, NUT_PASSWORD, UPS_NAME)
    prev_state = {}
    prev_connected = False
    was_connected = False
    first_poll = True

    while running:
        try:
            data = client.query()
            connected = True
        except Exception as e:
            log.warning('NUT query error: %s', e)
            data = {}
            connected = False

        if connected != prev_connected and not first_poll:
            if connected:
                state_label = 'Reconnected' if was_connected else 'Connected'
                try:
                    send_ntfy(NTFY_SERVER, NTFY_TOPIC,
                              f'{state_label} to NUT server at {NUT_HOST}:{NUT_PORT}',
                              f'NUT {state_label.lower()}', 3, 'recycle,ups', NTFY_TOKEN)
                except Exception as e:
                    log.warning('ntfy send failed: %s', e)
            else:
                try:
                    send_ntfy(NTFY_SERVER, NTFY_TOPIC,
                              f'Lost connection to NUT server at {NUT_HOST}:{NUT_PORT}',
                              'NUT disconnected', 4, 'warning,ups', NTFY_TOKEN)
                except Exception as e:
                    log.warning('ntfy send failed: %s', e)

        if connected:
            was_connected = True
        prev_connected = connected

        if connected:
            for ups_name, vars_ in data.items():
                status_str = vars_.get('ups.status', '')
                charge_str = vars_.get('battery.charge', '?')
                runtime_str = vars_.get('battery.runtime', '0')
                load_str = vars_.get('ups.load', '?')

                status, low_battery = parse_status(status_str)

                prev = prev_state.get(ups_name, {})
                prev_status = prev.get('status')
                prev_low = prev.get('low_battery', False)

                if not first_poll and ups_name in prev_state:
                    if prev_status != status:
                        if status == 'OB':
                            msg = (f'UPS "{ups_name}" on battery | '
                                   f'charge: {charge_str}% | '
                                   f'runtime: {format_runtime(runtime_str)} | '
                                   f'load: {load_str}%')
                            try:
                                send_ntfy(NTFY_SERVER, NTFY_TOPIC, msg,
                                          f'{ups_name} on battery', 3,
                                          'battery,ups', NTFY_TOKEN)
                                log.info('Sent: %s on battery', ups_name)
                            except Exception as e:
                                log.warning('ntfy send failed: %s', e)
                        elif prev_status == 'OB' and status == 'OL':
                            msg = (f'UPS "{ups_name}" back on line power | '
                                   f'charge: {charge_str}% | '
                                   f'runtime: {format_runtime(runtime_str)} | '
                                   f'load: {load_str}%')
                            try:
                                send_ntfy(NTFY_SERVER, NTFY_TOPIC, msg,
                                          f'{ups_name} back on line', 3,
                                          'electric_plug,ups', NTFY_TOKEN)
                                log.info('Sent: %s back on line', ups_name)
                            except Exception as e:
                                log.warning('ntfy send failed: %s', e)
                        else:
                            try:
                                send_ntfy(NTFY_SERVER, NTFY_TOPIC,
                                          f'UPS "{ups_name}" status: {status} | charge: {charge_str}%',
                                          f'{ups_name} status: {status}', 3,
                                          'ups', NTFY_TOKEN)
                                log.info('Sent: %s status %s', ups_name, status)
                            except Exception as e:
                                log.warning('ntfy send failed: %s', e)

                    if not prev_low and low_battery and status == 'OB':
                        msg = (f'UPS "{ups_name}" battery low! | '
                               f'charge: {charge_str}% | '
                               f'runtime: {format_runtime(runtime_str)}')
                        try:
                            send_ntfy(NTFY_SERVER, NTFY_TOPIC, msg,
                                      f'{ups_name} battery low', 4,
                                      'warning,battery,ups', NTFY_TOKEN)
                            log.info('Sent: %s battery low', ups_name)
                        except Exception as e:
                            log.warning('ntfy send failed: %s', e)
                    elif prev_low and not low_battery:
                        try:
                            send_ntfy(NTFY_SERVER, NTFY_TOPIC,
                                      f'UPS "{ups_name}" battery low cleared | charge: {charge_str}%',
                                      f'{ups_name} battery low cleared', 2,
                                      'battery,ups', NTFY_TOKEN)
                            log.info('Sent: %s battery low cleared', ups_name)
                        except Exception as e:
                            log.warning('ntfy send failed: %s', e)

                prev_state[ups_name] = {'status': status, 'low_battery': low_battery}

        first_poll = False

        for _ in range(POLL_INTERVAL):
            if not running:
                break
            time.sleep(1)

    log.info('Shutdown complete')


if __name__ == '__main__':
    main()
