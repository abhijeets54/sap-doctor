# SAP Doctor

An AI agent that finds out why something went wrong in SAP, and fixes it on the screen after you approved the fix.

It works through SAP GUI with your own SAP user, in any module. Nothing is installed in the SAP system: no RFC user, no ABAP code, no
add-on. SAP GUI can run on the same PC or in a remote desktop.

> **Version 0.9.** It was tested against a simulated SAP GUI and, module by module, in one live SAP S/4HANA test system. Try it in a test system first, and please
> [report](https://github.com/abhijeets54/sap-doctor/issues) what does not work.

## What it does

| | |
|---|---|
| **Finds the error** | On the screen that is open now, or earlier: dumps, failed updates, jobs, IDocs, queues, application logs, output, billing and delivery runs, failed goods movements, workflow |
| **Finds the cause** | Reads any table through SE16N and the display transactions, compares with a case that works, and looks at what was changed since. It says "the cause is" only if the rows it read show it and another cause is ruled out |
| **Writes a fix** | The exact entries, values, buttons, saves and the transport request: settings, master data, documents, releases, postings, reversals, restarts |
| **Asks you** | A window shows the whole fix. You approve or reject it. Without that, nothing is changed |
| **Does it** | In an SAP window of its own, step by step. Whatever was not approved is refused. If SAP asks for more, you see and decide the addition |
| **Checks it** | Reads SAP again: is the change there, and is the cause gone? You repeat the step that failed |

![The approval window with an example fix](docs/approval.png)

Some causes cannot be fixed on a screen: an error in a program, an SAP Note, a missing authorization. Others are your decision: a price, a
G/L account, whether a period is opened. Then SAP Doctor names the cause and says exactly what is missing and who can do it.

## What you need

- Windows 10 or 11 and [Python 3.11 or newer](https://www.python.org/downloads/). Python's own library is enough; Windows PowerShell 5.1 is part of
  Windows.
- SAP GUI for Windows with scripting switched on:
  - on the SAP server, the profile parameter `sapgui/user_scripting` is `TRUE` (transaction RZ11, by the system administrator)
  - in SAP Logon: Options, Accessibility & Scripting, Scripting: tick *Enable scripting*, and untick both notifications
- An SAP user that may display tables in SE16N, and may do whatever a fix has to do. Log on in English for the best results.
- [Claude Desktop](https://claude.ai/download), or [another program](#without-claude-desktop).

## Install

1. Download this repository as a zip file (green button *Code*, *Download ZIP*). Right-click the file, *Properties*, tick *Unblock* if it is
   there, *OK*. Then extract it to a folder that stays, for example `C:\sap-doctor`.
2. Double-click `setup.cmd` in this folder. It asks two things: where SAP GUI runs, and in which SAP systems fixes are allowed. It also connects
   Claude Desktop.
3. Go on with A or B.

### A. SAP GUI runs on this PC

4. Log on to SAP.
5. Open the folder in the File Explorer, type `cmd` into its address bar and press Enter. Then type:

   ```
   sap-doctor check
   ```

### B. SAP GUI runs in a remote desktop

4. Share your drive when you connect: *Remote Desktop Connection, Show Options, Local Resources, More, Drives*. If you are connected without it,
   connect again.
5. In the remote desktop, log on to SAP. Then open the folder that the setup showed, such as `\\tsclient\C\Users\Me\.sap-doctor\rdp`, and
   start `start-worker.cmd`. It asks once for the pairing code from the setup. Leave its window open.
6. On your own PC, open the folder in the File Explorer, type `cmd` into its address bar and press Enter. Then type:

   ```
   sap-doctor check
   ```

   Over a remote desktop every answer takes a little longer.

`check` goes the whole way, up to a table read in SAP. It changes nothing, and it says what to do if something is missing.

With pip, instead of the zip file: `pip install git+https://github.com/abhijeets54/sap-doctor`, then `sap-doctor setup`.

## Use it

Quit Claude Desktop completely, start it again and open a new chat. Leave the error open in SAP and ask, for example:

- *Look at my SAP screen. What is wrong?*
- *Invoice 90001234 has no accounting document. Why?*
- *Which errors happened since yesterday for user MILLER?*
- *IDoc 4711 is in status 51. Find the cause and fix it.*
- *MRP does not plan material 100-200 in plant 1000, but 100-300 works. What is different?*

Claude shows the cause with its evidence. If you want it fixed, say so. It asks for what only you can decide, then the approval window opens.
Your decision there is the only approval. After it, SAP Doctor starts by itself and works to the end.

Claude Desktop has its own question, *Allow Claude to use this tool?* It comes from Claude Desktop and not from SAP Doctor. You can choose to
always allow a tool there. SAP Doctor still changes nothing in SAP without your approval in its window.

SAP Doctor opens its own SAP windows and types only there. You can go on working in yours.

## What protects your system

- **Fixes only where you allow them.** Only in the systems of your settings file. Clients that SAP marks as productive, users and roles, releasing
  transport requests and HR data stay closed until you open them there. The agent has no tool to change this file.
- **You approve every fix** (or, with `sap-doctor away`, a few hours of fixes within limits that you set), in a window or a terminal, never in the chat. An approval belongs to exactly one version of a fix and ends after
  12 hours.
- **Code checks every step, not the AI model.** A value, button, save or transaction that is not in the approved fix is refused. So is the right
  value in the wrong row. The fix does not start if another SAP user is logged on, or if someone changed the entry since.
- **Your decisions stay yours.** Prices, amounts, quantities and G/L accounts must come from you.
- **Never:** programs, direct table edits, tables shared by all clients, system administration.
- **Everything is logged** in `log.txt`. Every line is sealed together with the line before it, so a change to the log is noticed.

Two things it cannot protect you from:

- What SAP shows is sent to the AI model you use, for example to Anthropic. Ask your company whether this is allowed. With `read_systems` and
  `blocked_tables` in the settings you decide what can be read. Passwords and card numbers are never read.
- The approval stops the tools of SAP Doctor, not other programs on your PC. Do not give the same assistant access to your files or a terminal
  while you use it.

## Settings

`settings.toml` in the folder `.sap-doctor` of your user folder explains every setting. The cases, reports and the log are in the same
folder. After a change nothing has to be started again.

## Commands

| | |
|---|---|
| `sap-doctor setup` | The two questions again, and the entry in Claude Desktop |
| `sap-doctor check` | Is everything in place, from the settings to a table read in SAP? |
| `sap-doctor chat` | Talk to SAP Doctor in the terminal |
| `sap-doctor approve` | Read and decide a fix in the terminal |
| `sap-doctor away` | Let it carry out fixes without asking for a few hours, in one test system and only for your own data. Closing the window ends it |
| `sap-doctor look` | What an SAP window shows right now |
| `sap-doctor recent --since 2026-12-23` | Errors that already happened |
| `sap-doctor explain F5 201` | A message with its long text |
| `sap-doctor read T001 BUKRS=1000` | Rows of a table |
| `sap-doctor diagnose 90001234` | Why did an invoice not reach accounting? |
| `sap-doctor price 4711` | Why does a sales order have no price? |

All of them, also without an AI model, are in `sap-doctor --help`.

## Without Claude Desktop

**Another program that uses MCP servers.** `sap-doctor setup --show-entry` shows what it needs.

**The chat in the terminal**, with your own access to a model:

```
pip install anthropic
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
sap-doctor chat
```

With the zip file, `sap-doctor chat` shows the exact command for your Python if the package is missing. The model is Claude Opus 5.6, which needs an
account with 30-day data retention. Change it under `[chat]` in the settings. There you can also choose any service with the interface of OpenAI's chat completions, such as a model on your own computer:

```toml
[chat]
provider = "openai"
address = "http://localhost:11434/v1"
model = "the-name-of-your-model"
```

The model has to be good at using tools. Small ones often are not.

## When something does not work

| What you see | What to do |
|---|---|
| Windows protected your PC, or a security warning | The zip file was not unblocked. Choose *More info*, *Run anyway*, or *Run* |
| *SAP Logon is not running here* | Start it. It must not run as administrator while SAP Doctor does not |
| *Scripting is switched off* | On the server: `sapgui/user_scripting`. On the PC: the options of SAP Logon. Then log on again |
| *The worker is not running in the remote desktop* | Start `start-worker.cmd` there and leave the window open. Is the drive shared? |
| Running scripts is disabled on this system | Your company blocks PowerShell scripts. Ask your IT department; do not work around it |
| SAP asks *A script is attempting to access SAP GUI* | Untick the notifications in the options of SAP Logon, under Scripting |
| Claude does not know SAP Doctor | Claude Desktop sometimes loses its list of servers. Quit it completely, run `setup.cmd` again, then start it |
| *All 6 SAP windows of this logon are open* | Close one. SAP Doctor needs one window for reading and one for a fix |

## How it is built

```
Claude Desktop, another program, or the chat
      |   22 tools (MCP over standard input and output)
SAP Doctor in Python: cases, evidence, diagnosis, approval, fix rules, log
      |   same PC: a pipe            remote desktop: signed files in a shared folder
worker.ps1 in Windows PowerShell, next to SAP GUI
      |   SAP GUI Scripting
SAP GUI, with your logon
```

`src/sapdoctor/guides` holds what the agent knows about each area as plain text. Improving these files makes it better without any code.

The tests need no SAP system:

```
set PYTHONPATH=src
python -m unittest discover -s tests -t .
```

They run the agent on a simulated company, and the real worker on a simulated SAP GUI.

## Thanks

How to work with SAP GUI through a remote desktop was learned from [sap-mcp-config-agent](https://github.com/oefgassem/sap-mcp-config-agent).

## Licence

[MIT](LICENSE). SAP and other SAP product names are trademarks of SAP SE. This project is not affiliated with SAP SE.
