# procedura_shell

A small terminal client for the Procedura / Lattice control websocket.

## Install

```bash
pip install -e .
```

## Run

```bash
procedura_shell "https://latticeui.scorchednebraska.com/sn/?slug=...&ctl=wss%3A%2F%2Flatticeui.scorchednebraska.com%3A33000%2F"
```

or

```bash
procedura_shell wss://latticeui.scorchednebraska.com:33000/
```

## Local commands

- `:help`
- `:auth`
- `:status`
- `:hello`
- `:keepalive`
- `:save-token TOKEN`
- `:clear-token`
- `:logout`
- `:async <cmd ...>`
- `:sync <cmd ...>`
- `:raw <json>`
- `:anchor`
- `:quit`
