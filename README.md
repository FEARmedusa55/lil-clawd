# lil-clawd

A tiny animated Clawd for Claude Code in the Claude desktop app. He stands beside the message box and reacts to what Claude is doing. An unofficial fan project, not made or endorsed by Anthropic.

## Install

In Claude Code:

```
/plugin install clawd-buddy --marketplace FEARmedusa55/lil-clawd
```

Then open a new Code chat. He shows in the desktop app only, not in the terminal.

| When | Clawd |
|---|---|
| Claude is thinking | Thought bubble |
| Editing or running commands | On a laptop |
| Reading files | Looks around |
| Searching the web or using agents | Runs |
| Needs your answer | Raises a hand |
| A step fails | Facepalms |
| Finished / stopped | Dances / looks disappointed |
| Quiet for 5 minutes | Meditates |

He stands in the margin beside the message box, or floats above its right end when the window is narrow. The plugin watches tool calls to pick a pose; it never approves, blocks or changes them. He animates even when the system asks for reduced motion.

To run the tests: `claude plugin test clawd-buddy`

## voice-clawd (scrapped)

An abandoned experiment, kept for reference: a Windows popup on Ctrl+Alt+Space where you talk or type, Claude Haiku answers out loud, and it can open apps and websites, set timers and control media. Speech is turned into text on the PC; the text goes to Claude through the signed-in `claude` command.

```
pip install PySide6 faster-whisper sounddevice numpy
python voice-clawd/clawd_voice.py
```

Turn off the Claude app's Quick Entry shortcut first, since it uses the same keys. The speech model downloads on first use.

## Artwork

Clawd and the sprites in this repository belong to Anthropic and come from the Claude desktop app.
