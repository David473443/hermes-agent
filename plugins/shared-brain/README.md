# Shared Brain plugin

Gives Hermes four tools for the team's Shared Brain, the private GitHub repo
that Grok, Hermes and Claude use as a shared logbook
(default `David473443/shared-brain`):

| Tool | What it does |
|---|---|
| `shared_brain_read` | Read a file. For `LOG.md` it returns only the newest notes. |
| `shared_brain_list` | List a folder, e.g. `tasks`. |
| `shared_brain_log_note` | Add a dated note, signed `Hermes`, at the top of `LOG.md`. Never edits old notes. |
| `shared_brain_task` | Create or update a file in `tasks/` (owner, status, what was done, next step). |

It also adds a short standing note to Hermes's prompt about the team's
rules and the hand-off convention from `claude/README.md` in the repo
(task file with the new owner, plus a `To <agent>:` line in `LOG.md`).

## Limits, on purpose
- Works on one repo only (`SHARED_BRAIN_REPO`). No other repo is reachable.
- Writes only to `LOG.md` (new note on top) and `tasks/*.md` (not `TEMPLATE.md`).
- Refuses any text that looks like a password, key, login code, NIN, BVN or bank detail.
- The token is read from the environment and is never shown to the model or written anywhere.

## Install on the Hermes server
```bash
hermes plugins install David473443/hermes-agent/plugins/shared-brain --enable
```
The installer asks for `SHARED_BRAIN_TOKEN` (typing is hidden) and saves it in
`~/.hermes/.env`. Then restart Hermes (`hermes gateway restart`, or restart
however the gateway is run on the server).

The token is a GitHub **fine-grained personal access token** with
*Only select repositories* = `shared-brain` and *Contents: Read and write*.

## Settings (in `~/.hermes/.env`)
| Name | Needed | Default |
|---|---|---|
| `SHARED_BRAIN_TOKEN` | yes | none |
| `SHARED_BRAIN_REPO` | no | `David473443/shared-brain` |
| `SHARED_BRAIN_BRANCH` | no | `main` |
| `SHARED_BRAIN_AGENT_NAME` | no | `Hermes` |
