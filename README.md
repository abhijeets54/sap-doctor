# SAP Doctor

An AI agent that finds out why something went wrong in SAP, and fixes it on the screen after you approved the fix.

It works through SAP GUI with your own SAP user, in any module. Nothing is installed in the SAP system: no RFC user, no ABAP code, no
add-on. SAP GUI can run on the same PC or in a remote desktop.

> **Version 0.9.** It was tested against a simulated SAP GUI and, module by module, in one live SAP S/4HANA test system. Try it in a test system first, and please
> [report](https://github.com/abhijeets54/sap-doctor/issues) what does not work.

**Want to try it?** Follow the [installation in 7 steps](#install). Every click is explained.

## What it does

| | |
|---|---|
| **Finds the error** | On the screen that is open now, or earlier: dumps, failed updates, jobs, IDocs, queues, application logs, output, billing and delivery runs, failed goods movements, workflow |
| **Finds the cause** | Reads any table through SE16N and the display transactions, compares with a case that works, and looks at what was changed since. It says "the cause is" only if the rows it read show it and another cause is ruled out |
| **Looks it up** | Before every fix, the assistant searches SAP Help, SAP Notes, the SAP Community and blogs. You see the pages, with links, before you approve |
| **Writes a fix** | The exact entries, values, buttons, saves and the transport request: settings, master data, documents, releases, postings, reversals, restarts |
| **Asks you** | A window shows the whole fix. You approve or reject it. Without that, nothing is changed |
| **Does it** | In an SAP window of its own, step by step. Whatever was not approved is refused. If SAP asks for more, you see and decide the addition |
| **Checks it** | Reads SAP again: is the change there, and is the cause gone? You repeat the step that failed |

![The approval window with an example fix](docs/approval.png)

Some causes cannot be fixed on a screen: an error in a program, an SAP Note, a missing authorization. Others are your decision: a price, a
G/L account, whether a period is opened. Then SAP Doctor names the cause and says exactly what is missing and who can do it.

## Before you start

You do not need to know programming. Plan about 30 minutes for the first installation. You need:

| What | How to check it |
|---|---|
| A PC with **Windows 10 or 11** | SAP Doctor does not run on a Mac |
| **SAP GUI for Windows** | You open SAP with *SAP Logon*, on this PC or in a remote desktop. SAP in a browser (Fiori, Web GUI) is not enough |
| A **test, training or development system** | Do not start with a productive system |
| Your **own SAP user** that may use transaction **SE16N** | Open SE16N in SAP and display table `T000`. If you see rows, it is fine. If not, ask your authorization team |
| **An AI** | The easiest and most tested one is **Claude Desktop** with a Claude account: [download it here](https://claude.ai/download) and sign in once. You can also use [another app, or your own key](#other-ai-apps-and-your-own-key) of OpenAI, Gemini, OpenRouter or another service |
| The **permission of your company** | What SAP shows is sent to the AI model. Read [What protects your system](#what-protects-your-system) first |

**Two words that come up often:**

- **Your PC** is the computer in front of you. Python, Claude Desktop and SAP Doctor are installed there.
- **Remote desktop (RDP)** is a second Windows computer that you open in a window on your PC. Some companies run SAP GUI only there. If you
  open SAP Logon directly on your PC, you do not use one, and you can skip step 5.

## Install

Do the steps in this order. You do them only once.

You use Claude Code in the terminal instead of Claude Desktop? Then start [here](#claude-code-also-inside-the-remote-desktop).

[1 Python](#step-1-install-python) ·
[2 Scripting in SAP](#step-2-allow-scripting-in-sap) ·
[3 Download](#step-3-download-sap-doctor) ·
[4 Setup](#step-4-run-the-setup) ·
[5 Remote desktop](#step-5-only-with-a-remote-desktop-start-the-worker) ·
[6 Check](#step-6-check-that-everything-works) ·
[7 First question](#step-7-ask-your-first-question)

### Step 1: Install Python

SAP Doctor is written in Python, so your PC needs it. Do this on your PC, not in the remote desktop.

1. Press the Windows key, type `cmd` and press Enter. A black window opens. It is called the *Command Prompt*.
2. Type this and press Enter:

   ```
   py -3 --version
   ```

3. If you see `Python 3.11` or a higher number, such as `Python 3.14`, you have it already. Go to step 2.
4. If not, open [python.org/downloads](https://www.python.org/downloads/), download the *Python install manager* for Windows, open the file and
   click *Install*.
5. Close the black window and open a new one, as in point 1. Type this and press Enter:

   ```
   py install default
   ```

   If it asks a question, type `y` and press Enter.
6. Repeat point 2. You should see the version now.

### Step 2: Allow scripting in SAP

SAP Doctor reads and fills SAP screens with *SAP GUI Scripting*, a standard function of SAP GUI. It must be allowed in two places.

**In SAP Logon.** If you use a remote desktop, do this there.

1. Open SAP Logon. Click the small icon at the top left corner of its window and choose *Options*.
2. Open *Accessibility & Scripting*, then *Scripting*.
3. Tick **Enable scripting**.
4. Untick **Notify when a script attaches to SAP GUI** and **Notify when a script opens a connection**. Otherwise SAP asks you again and again.
5. Click *OK*.

If the options are grey, your company has locked them. Ask your IT department.

**On the SAP server.**

1. Log on to SAP and open transaction `RZ11`.
2. Enter the parameter `sapgui/user_scripting` and display it.
3. The current value must be `TRUE`. If it is, you are done.
4. If it is `FALSE`, or if you may not open RZ11, send this to your SAP Basis administrator:

   > Please set the profile parameter sapgui/user_scripting to TRUE in our test system. I need SAP GUI Scripting for a tool that analyses errors.
   > A change in RZ11 is lost when the system restarts. To keep it, please also set it in the profile with RZ10.

5. After the change, log off from SAP and log on again.

### Step 3: Download SAP Doctor

Do this on your PC, not in the remote desktop.

1. On [the page of SAP Doctor](https://github.com/abhijeets54/sap-doctor), click the green button **Code**, then **Download ZIP**.
2. Open your *Downloads* folder. Right-click the file `sap-doctor-main.zip` and choose *Properties*. If there is a box **Unblock** at the
   bottom, tick it. Click *OK*.
3. Right-click the file again and choose *Extract All*. Replace the suggested folder with `C:\` and click *Extract*.
4. You now have the folder `C:\sap-doctor-main`. Open it. You should see `setup.cmd` and `check.cmd`. Windows may show them as `setup` and
   `check`.

Keep this folder. SAP Doctor runs from it, so do not move, rename or delete it later. If your company does not let you write to `C:\`, use another
folder that stays, such as `C:\Users\YourName`.

### Step 4: Run the setup

1. Log on to SAP, if SAP GUI runs on your PC.
2. In the folder `C:\sap-doctor-main`, double-click **`setup.cmd`**. If Windows shows a warning, choose *More info*, *Run anyway*, or *Run*.
3. A black window opens and asks where SAP GUI runs:

   ```
   Where does SAP GUI run?
     1  on this PC
     2  in a remote desktop (RDP)
   Type 1 or 2 [1]:
   ```

   Type `1` or `2` and press Enter.
4. Then it asks in which systems SAP Doctor may change something:

   ```
   Systems for fixes [none]:
   ```

   Type the system ID, a slash and the client of your **test system**, for example `S4D/100`. You find both in SAP under *System, Status*, or
   at the bottom right of the SAP window. If you want SAP Doctor only to find causes and never to change anything, just press Enter.
5. It asks which AI you want to use:

   ```
   Which AI do you want to use?
     1  Claude Desktop (the one that is tested most)
     2  the ChatGPT desktop app or Codex
     3  Cursor
     4  Gemini CLI
     5  another app that can start MCP servers on this PC, such as VS Code or LM Studio
     6  no app: a key of Claude, OpenAI, Gemini, OpenRouter or another service, in SAP Doctor's own chat
   ```

   These steps go on with `1`. For the other numbers, read [Other AI apps and your own key](#other-ai-apps-and-your-own-key).
6. It asks you to quit Claude Desktop. Closing the window of Claude is not enough: right-click the Claude icon next to the clock (it may be behind the
   small arrow **^**) and choose *Quit*. Then press Enter in the black window.
7. With a remote desktop, the window also shows a **folder** and a **pairing code**. You need both in step 5, so leave the window open.

If you typed something wrong, or want to use another AI, double-click `setup.cmd` again. It asks the same questions, and your new answers replace the
old ones.

### Step 5: Only with a remote desktop: start the worker

Skip this step if SAP GUI runs on your PC.

The *worker* is a small program that runs next to SAP in the remote desktop. It gets its orders from SAP Doctor through a folder on your PC.
So the remote desktop must be able to see drive C: of your PC.

1. On your PC, open *Remote Desktop Connection*. If you are connected already, disconnect first.
2. Click *Show Options*, open the tab *Local Resources*, click *More*, open *Drives*, tick **C:** and click *OK*. Then connect.
3. **In the remote desktop**, log on to SAP.
4. In the remote desktop, open the File Explorer. Click into its address bar, type the folder that the setup showed, and press Enter. It looks
   like this, with your own Windows name:

   ```
   \\tsclient\C\Users\YourName\.sap-doctor\rdp
   ```

5. Double-click **`start-worker.cmd`**. If Windows asks whether to run it, choose *Run* or *Open*.
6. Type the pairing code from the setup and press Enter. It looks like `ABCD-EFGH-JKLM-NPQR-STUV`. You type it only once. Keep it to yourself.
7. The window says that the worker is **ready**. Leave it open. You can minimize it. The line *UNC paths are not supported* is harmless.

### Step 6: Check that everything works

On your PC, open the folder `C:\sap-doctor-main` and double-click **`check.cmd`**. It tests every part, up to reading one row in SAP, and changes
nothing. Every line should begin with `OK`:

```
OK       Settings        C:\Users\YourName\.sap-doctor\settings.toml
OK       SAP GUI         ...
OK       Logged on       S4D/100, SAP user ...
OK       Tables          read 1 row of T000 with SE16N in ...
OK       Fixes           allowed in S4D/100 (...), after you approved each one
OK       Approval        a window opens for every fix, and you decide there
OK       Claude Desktop  connected. ...

Everything works. Now ask your AI, for example: "Look at my SAP screen. What is wrong?"
```

- `NOTE` is only information. For example, fixes are not allowed in this system.
- `PROBLEM` tells you what is missing and what to do. Do that, then double-click `check.cmd` again. More help is
  [below](#when-something-does-not-work).

### Step 7: Ask your first question

1. Start Claude Desktop and open a new chat.
2. Click **+** next to the text box and look at *Web search*. It should have a tick, because SAP Doctor looks every fix up in SAP's documentation
   first. If your version has no such switch, Claude searches by itself. On a company account, an administrator may have to allow it.
3. Type: *Use SAP Doctor. Is it connected, and to which SAP system?*
4. Claude Desktop asks whether it may use the tool. Allow it. This question comes from Claude Desktop, and you will see it once for each tool if you
   choose to always allow it. SAP Doctor still changes nothing in SAP without your approval in its own window.
5. Claude should name your system. The installation is finished.

## Use it

### An example from start to end

1. Leave the error open in SAP and ask in Claude Desktop: *Look at my SAP screen. What is wrong?*
2. SAP Doctor opens its own SAP window and reads there. This can take a few minutes. Do not type in that window. You can go on working in yours.
3. Claude tells you the cause and shows the rows from SAP that prove it.
4. If you want it repaired, write: *Fix it.* Claude looks the fix up on the web and asks for what only you can decide, such as a price or a G/L
   account.
5. A window shows the whole fix. **Read it.** Check the system, the values and the transport request. Red text marks a value that the assistant
   suggested, or that nothing was found on the web. A click on a link opens the page. Then click *Approve this fix* or *Reject*.
6. After your approval, SAP Doctor carries out the fix by itself and checks the result in SAP.
7. Repeat the step that failed before, and tell Claude whether it works now.

### More things you can ask

- *Invoice 90001234 has no accounting document. Why?*
- *Which errors happened since yesterday for user MILLER?*
- *IDoc 4711 is in status 51. Find the cause and fix it.*
- *MRP does not plan material 100-200 in plant 1000, but 100-300 works. What is different?*

A good question names the document, material or user, the transaction, and what you expected. If you are logged on to several systems, name the
system too.

### Every day

You do not install anything again. After a restart of your PC:

1. With a remote desktop: connect with drive C: shared, log on to SAP there, and start `start-worker.cmd` from the same folder as in step 5. It
   remembers the pairing code.
2. Without a remote desktop: log on to SAP.
3. Open Claude Desktop and ask.

### Update or remove it

- **Update:** quit Claude Desktop, download the new zip file and extract it to the same place as in step 3. Choose to replace the files. Then
  start Claude Desktop again. Your settings stay.
- **Remove:** in Claude Desktop, open *Settings, Developer, Edit Config*, and delete the part `"sap-doctor"`. Quit Claude Desktop. Then delete the
  folder `C:\sap-doctor-main` and the folder `.sap-doctor` in your user folder. The second one also holds your cases and the log.

## What protects your system

- **Fixes only where you allow them.** Only in the systems of your settings file. Clients that SAP marks as productive, users and roles, releasing
  transport requests and HR data stay closed until you open them there. The agent has no tool to change this file.
- **You approve every fix** (or, with `sap-doctor away`, a few hours of fixes within limits that you set), in a window or a terminal, never in the chat. An approval belongs to exactly one version of a fix and ends after
  12 hours.
- **Code checks every step, not the AI model.** A value, button, save or transaction that is not in the approved fix is refused. So is the right
  value in the wrong row. The fix does not start if another SAP user is logged on, or if someone changed the entry since.
  One exception: on the initial screen of a transaction, it may empty a field that SAP filled in from memory, such as the last material.
- **Your decisions stay yours.** Prices, amounts, quantities and G/L accounts must come from you.
- **Never:** programs, direct table edits, tables shared by all clients, system administration.
- **Everything is logged** in `log.txt`. Every line is sealed together with the line before it, so a change to the log is noticed.

Three things it cannot protect you from:

- What SAP shows is sent to the AI model you use, for example to Anthropic, OpenAI or Google. Free keys often allow the service to use what you send. Ask your company whether this is allowed. With `read_systems` and
  `blocked_tables` in the settings you decide what can be read. Passwords and card numbers are never read.
- The assistant does the web search, not SAP Doctor. It is told to search only with SAP's own terms, never with your document numbers, names or
  system IDs, and to give only pages that it found. SAP Doctor cannot check
  what an app searches, so open the page if a fix matters. In its own chat you see every search, and a page that no search found is refused. To work without the web, set
  `look_up = false` in the settings, and switch off the web search in Claude Desktop.
- The approval stops the tools of SAP Doctor, not other programs on your PC. Do not give the same assistant access to your files or a terminal
  while you use it.

## Settings

`settings.toml` in the folder `.sap-doctor` of your user folder explains every setting. Open it with Notepad. The cases, reports and the log are in the same
folder. After a change nothing has to be started again.

## Commands

You do not need them for the daily work. To use one, open the folder of SAP Doctor in the File Explorer, type `cmd` into its address bar, press Enter
and type the command. `check.cmd` and `setup.cmd` do the same as the first two with a double-click.

| | |
|---|---|
| `sap-doctor setup` | The questions again: where SAP runs, where fixes are allowed, which AI |
| `sap-doctor check` | Is everything in place, from the settings to a table read in SAP? |
| `sap-doctor chat` | Talk to SAP Doctor in the terminal, with your own key. The same as `chat.cmd` |
| `sap-doctor approve` | Read and decide a fix in the terminal |
| `sap-doctor away` | Let it carry out fixes without asking for a few hours, in one test system and only for your own data. Closing the window ends it |
| `sap-doctor look` | What an SAP window shows right now |
| `sap-doctor recent --since 2026-12-23` | Errors that already happened |
| `sap-doctor explain F5 201` | A message with its long text |
| `sap-doctor read T001 BUKRS=1000` | Rows of a table |
| `sap-doctor diagnose 90001234` | Why did an invoice not reach accounting? |
| `sap-doctor price 4711` | Why does a sales order have no price? |

All of them, also without an AI model, are in `sap-doctor --help`.

## Other AI apps and your own key

The approval window and all rules that protect your system are the same with every AI. How good the diagnosis is depends on the model: it has to be
good at using tools, and small models often are not. **Tested in a live SAP system: only Claude Desktop.** The others follow the documentation of
each app and service, so please [report](https://github.com/abhijeets54/sap-doctor/issues) how it went.

### Another app

The app must be able to start an MCP server on your PC (also called *local* or *stdio*). Websites such as chatgpt.com or gemini.google.com and apps on a phone
cannot do that, so they cannot reach your SAP.

| App | In the setup |
|---|---|
| ChatGPT desktop app, Codex | Type `2`. The setup connects it. Start the app again |
| Cursor | Type `3`. The setup connects it. Start the app again |
| Gemini CLI | Type `4`. The setup connects it. Start it again |
| Claude Code | Type `5`, then follow [these steps](#claude-code-also-inside-the-remote-desktop) |
| VS Code, LM Studio and others | Type `5`. The setup shows the text that you add to the settings of the app |

Switch on the web search of the app, if it has one. Otherwise the approval window says that nothing was looked up.

### Claude Code, also inside the remote desktop

Claude Code is Claude in the terminal, such as PowerShell. If it runs on the same computer as SAP GUI, for example both in the remote desktop, you
need no worker and no pairing code. **This way was not tested in a live SAP system yet.**

Do everything on that computer, also where the guide says "on your PC, not in the remote desktop":

1. Do [steps 1 to 3](#step-1-install-python) of the installation: Python, scripting in SAP, download.
2. Log on to SAP and double-click `setup.cmd`. Type `1` (SAP GUI on this PC), then your test system, then `5` (another app).
3. Open PowerShell and run this. Change the folder if yours is different:

   ```
   claude mcp add --scope user sap-doctor -- cmd /c C:\sap-doctor-main\sap-doctor.cmd serve
   ```

4. Double-click `check.cmd`. A `NOTE` about Claude Desktop is fine.
5. Start `claude` and type `/mcp`. `sap-doctor` should be connected. Then ask: *Look at my SAP screen. What is wrong?*

The approval window opens on the same computer, so keep the remote desktop open while SAP Doctor works.

Claude Code can also run commands on this computer, and the approval of SAP Doctor does not cover them. Use a test system only, and do not let Claude
Code run commands without asking you.

### Your own key

A key (*API key*) lets SAP Doctor's own chat use an AI model directly. The service sends you the bill, and it is separate from a subscription such as Claude
Pro or ChatGPT Plus.

1. Double-click `setup.cmd` and answer the first two questions. Type `6` for the AI, then the number of your service. The setup shows the page where you get a key.
2. Copy the key and paste it into the black window with a right-click. You do not see it while you paste. Press Enter.
3. The setup tests the key and suggests a model. Press Enter to take it, or type another name.
4. Double-click **`chat.cmd`** and ask, for example: *Look at my SAP screen. What is wrong?* A fix is shown in the same window, and you type YES or NO.

| Service | Looks fixes up on the web | Good to know |
|---|---|---|
| Claude | Yes | Needs one more package. The setup shows the command |
| OpenAI | Yes | |
| Gemini | Yes, if your key allows Google Search | A free key allows only a few questions a day, too few for most repairs, and Google may use what you send. Never use it with real company data |
| OpenRouter | Yes, for a small extra price | Many models with one key |
| Other services, and models on your PC such as with Ollama | No | They need the interface of OpenAI's chat completions |

On Windows, the key is stored so that only your Windows user can read it. If a service says that its limit of the minute is reached, the chat waits and
goes on by itself.

### For people who know the command line

`pip install "sap-doctor[chat] @ git+https://github.com/abhijeets54/sap-doctor"`, then `sap-doctor setup`. `sap-doctor setup --show-entry` shows what a program needs to
start the MCP server. Instead of a saved key, `key_from` under `[chat]` in the settings names an environment variable. For Claude, `ant auth login` works
too ([quickstart](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)). The suggested model, Claude Opus 5.6, needs an account with 30-day data retention.

## When something does not work

Double-click `check.cmd` first. It names the part that does not work.

| What you see | What to do |
|---|---|
| *Windows protected your PC*, or a security warning | The zip file was not unblocked (step 3). Choose *More info*, *Run anyway*, or *Run* |
| *SAP Doctor needs Python 3.11 or newer* | Do step 1 again. Did you start the file on your PC, and not in the remote desktop? |
| `py` *is not recognized* | Python is not installed, or the black window was open before the installation. Open a new one |
| *Claude Desktop: your Python comes from the Microsoft Store* | The setup shows a text to copy. In Claude Desktop, open *Settings, Developer, Edit Config* and add it. Then quit Claude Desktop and start it again |
| *SAP Logon is not running here* | Start it and log on. It must not run as administrator while SAP Doctor does not |
| *Scripting is switched off* | Do step 2 again, in SAP Logon and on the server. Then log off and log on again |
| *Nobody is logged on to SAP* | Log on to the system with the problem |
| Windows cannot find `\\tsclient\C\...` | Drive C: is not shared. Disconnect, tick the drive (step 5) and connect again |
| *The worker is not running in the remote desktop* | Start `start-worker.cmd` there and leave the window open |
| The pairing code is lost, or *This code does not fit* | It is on your PC, in the file `pairing-code.txt` in the folder `.sap-doctor` of your user folder |
| *Running scripts is disabled on this system* | Your company blocks PowerShell scripts. Ask your IT department; do not work around it |
| SAP asks *A script is attempting to access SAP GUI* | Click *OK*. To stop the question, untick the notifications (step 2) |
| *The service did not accept your key* | Double-click `setup.cmd` and paste the key again. Copy all of it, without spaces |
| *The limit of your key is reached* | Free keys allow few questions. Try again tomorrow, choose a smaller model in `setup.cmd`, or use a paid key |
| Claude does not know SAP Doctor | Quit Claude Desktop with its icon next to the clock, double-click `setup.cmd`, then start Claude Desktop. If it still does not work on a company account, ask your administrator whether local MCP servers are allowed |
| *NOTHING LOOKED UP on the web* in the approval window | The assistant had no web search or found nothing. In Claude Desktop, click **+** and tick *Web search*. You can still approve the fix |
| *All 6 SAP windows of this logon are open* | Close one. SAP Doctor needs one window for reading and one for a fix |
| It is slow | In a remote desktop every answer takes a little longer. A search over many errors can take minutes |

**Still stuck?** [Open an issue](https://github.com/abhijeets54/sap-doctor/issues) with the text that `check.cmd` shows. First remove the names of your
systems, users and customers, because everybody can read it.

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
