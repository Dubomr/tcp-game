# TCP Game

A turn-based game for two players, built on a simplified TCP-like protocol.
Two programs talk over a socket connection and send packets to each other.
Every packet has four values: **seq**, **ack**, **rwnd** and **length**.
The goal is to send valid packets, catch the impossible packets of the other
player and earn points.

The game uses sequence and acknowledgment numbers, flow control (rwnd),
Go-Back-N and duplicate ACKs. Congestion control, connection management and
the retransmission timeout are not part of the game.

**▶ Play it in your browser:** a JavaScript version with the same rules runs on my portfolio. Play either side against the machine: [dubomr.github.io/#tcpgame](https://dubomr.github.io/#tcpgame)

![Game window](docs/window.png)

## Contents

- [Features](#features)
- [Installation](#installation)
- [How to Run](#how-to-run)
- [Game Rules](#game-rules)
- [Timeline Graph](#timeline-graph)
- [Playing on Two Computers](#playing-on-two-computers)
- [Message Format](#message-format)
- [Project Structure](#project-structure)
- [Running the Tests](#running-the-tests)
- [License](#license)

## Features

- Client-server architecture: `server.py` (Player A) listens, `client.py`
  (Player B) connects. Both can run on the same computer.
- **Two-player mode** (human vs. human) and **auto mode** (human vs. machine).
- Auto mode settings: the machine's impossible packets, pretended losses and
  random lengths can be switched off, and its maximum packet length can be set.
- Background validity check of every packet. The result is shown only when
  the scenario is finished.
- ERROR handling, cancelling of impossible packets and a score that is always
  the same on both sides.
- Go-Back-N with retransmission after three duplicate ACKs.
- Flow control with rwnd, including rwnd = 0.
- Adjustable response time limit (60 seconds by default).
- Live packet timeline graph that can be saved as PNG, and a log that can be
  saved as a text file.

## Installation

Requirements: **Python 3.10+**, **Tkinter** (for the window) and
**Matplotlib** (only for saving the graph as PNG). No other libraries are
needed.

```bash
git clone https://github.com/Dubomr/tcp-game.git
cd tcp-game
```

**Windows / macOS** (Tkinter is included in the python.org installer):

```bash
pip install -r requirements.txt
```

**Ubuntu / Debian / WSL:**

```bash
sudo apt update
sudo apt install -y python3 python3-tk python3-matplotlib
```

Check the installation (use `python3` on Linux and macOS):

```bash
python -c "import tkinter, matplotlib; print('ok')"
```

## How to Run

Start the server first, then the client (on Linux and macOS use `python3`):

```bash
python server.py
python client.py
```

On the first screen choose a mode:

- **Two-player mode:** the server player presses *Start and wait for the
  client*. The client player types the server address and presses *Connect*.
  On the same computer the address is `127.0.0.1`. The default port is 5000.
- **Auto mode:** start only one program. The machine player starts in the
  background as the other program. With `server.py` you are Player A and you
  send the first packet; with `client.py` you are Player B.

In the game window, type the four values and press *Send packet* (or Enter),
or press *Send ERROR*.

### Command line options

| Option | Description |
| --- | --- |
| `--host` | Server address (client only, default `127.0.0.1`) |
| `--port` | Port number (default `5000`) |
| `--limit` | Response time limit in seconds (default `60`) |
| `--auto` | Select auto mode on the start screen |
| `--no-traps` | The machine never sends impossible packets |
| `--no-loss` | The machine never pretends that a packet was lost |
| `--no-vary` | The machine always uses rwnd 100 and its maximum packet length |
| `--max-len` | Largest packet the machine sends, 1-100 (default `10`) |
| `--machine` | Run the program as the machine player, without a window |
| `--debug` | Write the validity result of every packet to `tcpgame_debug_A.log` / `tcpgame_debug_B.log` |

## Game Rules

### Starting state

Both sides start with `seq = 0`, `ack = 0` and `rwnd = 100`, and the score
is 0 : 0. Player A sends the first packet, then the players send packets in
turns. There is no time limit for the game; it goes on until a player closes
the window.

### Valid and impossible packets

A packet is **impossible** only if it breaks one of these rules:

1. `length` is at least 1.
2. `rwnd` is between 0 and 100.
3. `rwnd` can only shrink by the bytes received since the last packet. It can
   grow freely.
4. `seq` is the next byte the sender has to send (no gaps, no overlaps).
5. `ack` is never smaller than the previous ack (cumulative ACK).
6. `ack` does not acknowledge bytes that were never sent.
7. `ack` is on a packet boundary.
8. `seq + length` is not beyond the last received ack + the rwnd of the other
   side (flow control).

Lost packets are repaired with **Go-Back-N** and **duplicate ACKs**: after the
same ack is received four times (three duplicate ACKs), the sender must go
back and send the missing data again, one packet per turn. There is no
retransmission timeout.

A player may **pretend that a packet was lost** by repeating the previous ack.
This is a valid move and gives no points.

### ERROR and scoring

Instead of a packet, a player can send **ERROR** to say that the last packet
was impossible. When player A sends an impossible packet to player B:

| Scenario | What happens | Points |
| --- | --- | --- |
| 1. B catches it | B answers with ERROR | B +1 |
| 2. B misses it, A reports it | B answers normally, then A sends ERROR | A +1 |
| 3. Nobody notices | B answers normally, A also answers normally | A −1, B −1 |

In all three scenarios the impossible packet and everything after it is
cancelled, and the game continues from the last valid state.

| Other situations | Points |
| --- | --- |
| Wrong ERROR (the last packet was valid) | −1, and the same player must send a proper packet |
| No response within the time limit | −1 for the player who must send |
| Pretending that a packet was lost | 0 |

The program checks every packet in the background, but it does not show the
result until the scenario is finished. Both programs always show the same
score.

### rwnd = 0

If a player sends `rwnd = 0`, the other player has no room to send any data.
In this case the player who closed the window must send again (a window
update with a larger rwnd). If this player does not send within the time
limit, this player loses 1 point. A packet sent into a closed window is
impossible.

### Auto mode

The machine builds its packets from the connection state and uses the same
validity check to find impossible packets, so it always catches them. In
normal play it sometimes sends an impossible packet on purpose and sometimes
pretends that a packet was lost. Both behaviors can be switched off in the
window (*All off*); then the machine always sends valid
packets with rwnd 100. Their length is the *Max packet length* setting
(default 10, or `--max-len`), or less if the free window is smaller; when the
window is 0 the machine sends nothing. The setting can also be changed during
the game.

## Timeline Graph

Every packet is drawn as an arrow between A and B, like the classic TCP
segment exchange diagrams. Impossible packets are red, cancelled packets are grey
and dashed. The example below shows three duplicate ACKs and Go-Back-N:

![Timeline graph](docs/timeline_cases_1-3.png)

More graphs of the same sample game are in the [docs](docs) folder, together
with its [log](docs/sample_run_log.txt).

## Playing on Two Computers

- **Same network:** the server screen shows the IP address of the server
  computer. The client enters this address. Allow Python in the firewall if
  it asks.
- **Different networks:** the client cannot reach a home computer directly.
  Use a VPN like Tailscale on both computers, or an SSH tunnel through a
  server with a public IP:

  ```bash
  # on the server player's computer
  ssh -N -R 5000:localhost:5000 user@SERVER_IP
  # on the client player's computer, then connect to 127.0.0.1
  ssh -N -L 5000:localhost:5000 user@SERVER_IP
  ```

## Message Format

The programs exchange one text line per message:

```
HELLO TCPGAME/1 <limit>
PKT <n> <hash> <seq> <ack> <rwnd> <length>
ERROR <n> <hash>
TIMEOUT <n> <hash>
LIMIT <n> <hash> <seconds>
REJECT <n> <hash>
BYE
```

`n` is the number of the event and `hash` is a CRC32 of all earlier events.
A message is applied only if both values match, so both programs always have
the same history and the same score.

## Project Structure

```
server.py            server program (Player A)
client.py            client program (Player B)
tcpgame/
    tcp_rules.py     packets, connection state, validity rules
    game.py          turns, ERROR scenarios, cancelling, score, time limit
    peer.py          message format, keeping both sides in agreement
    net.py           socket connection
    bot.py           machine player of auto mode
    machine.py       runs the machine player over a socket
    timeline.py      timeline graph (window and PNG)
    gui.py           game window
tests/               automated tests
docs/                screenshot, timeline graphs and log of a sample game
```

## Running the Tests

```bash
python -m unittest discover -s tests
```

The tests cover the validity rules, the scoring scenarios, a classic
duplicate-ACK and Go-Back-N example, and complete sample games.

## License

This project is licensed under the [MIT License](LICENSE).
