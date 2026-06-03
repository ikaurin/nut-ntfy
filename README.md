# nut-ntfy

Monitor Network UPS Tools (NUT) servers and send state change notifications via [ntfy](https://ntfy.sh).

Sends notifications only on state transitions: on battery, back on line, battery low, low battery cleared, NUT connection lost/reconnected.

## Quick start

```bash
cp .env.sample .env
# edit .env and set NUT_HOST, NTFY_SERVER, NTFY_TOPIC
docker compose up -d
```

## Configuration

All via environment variables:

| Variable | Required | Default | Description |
|---|---|---|---|
| `NUT_HOST` | yes | — | NUT server hostname or IP |
| `NUT_PORT` | no | `3493` | NUT upsd port |
| `NUT_USERNAME` | no | — | NUT auth username |
| `NUT_PASSWORD` | no | — | NUT auth password |
| `UPS_NAME` | no | — | Monitor specific UPS; unset = all |
| `NTFY_SERVER` | yes | — | ntfy server URL (e.g. `https://ntfy.sh`) |
| `NTFY_TOPIC` | yes | — | ntfy topic to publish to |
| `NTFY_TOKEN` | no | — | ntfy auth token |
| `POLL_INTERVAL` | no | `30` | Seconds between polls |

## Simulator

For testing without a real UPS:

```bash
# Terminal 1 — fake NUT server
python3 nut_simulator.py

# Terminal 2 — monitor (set host to 127.0.0.1)
NUT_HOST=127.0.0.1 NTFY_SERVER=https://ntfy.sh NTFY_TOPIC=test POLL_INTERVAL=5 \
  python3 nut_monitor.py
```

Press Enter in the simulator to cycle through UPS states.

## Notifications

| Event | Priority | Tags |
|---|---|---|
| On battery | 3 | `battery,ups` |
| Back on line | 3 | `electric_plug,ups` |
| Battery low | 4 | `warning,battery,ups` |
| Low battery cleared | 2 | `battery,ups` |
| NUT disconnected | 4 | `warning,ups` |
| NUT connected | 3 | `recycle,ups` |
| NUT reconnected | 3 | `recycle,ups` |

## License

MIT
