# Shinjuku private AI for Hermes Agent

![Shinjuku: private AI models in Hermes](docs/hermes-ai-card.png)

Private AI models in Hermes, paid per request in USDC from your own Shinjuku wallet on this computer: no account and no card. A first question in a new chat on DeepSeek, with the free chat title (`hermes model` offers it, yes by default), cost 0.006 USDC paid from the balance on 5 December 2026 (a paid title added 0.0005 USDC), and 0.0027 USDC paid from the AI credit on 6 December 2026. Step 5 says how the model menu shows prices. For Linux and Windows, with Hermes Agent 0.23.6 or newer. Not for macOS: the Shinjuku wallet does not run there yet.

This page describes plugin 1.0.6 with the Shinjuku wallet __VERSION__ (`shinjuku --version` shows yours). Version 1.0.6 is 1.0.5 with clearer words for a user who has no wallet yet: the key question and `hermes model` say where the wallet comes from, and the row in `hermes model` starts with "Shinjuku private AI". Version 1.0.5 is 1.0.4 with one repair (after an answer that you stopped, `/retry` no longer pays a second time), corrected words, one install path, and one line less in `/usage`; the runs below are runs of 1.0.4 and earlier versions, except the run of 16 December 2026. We ran every step of this page in Hermes Agent 1.0.0 and 1.0.1, with earlier versions of the wallet. In Hermes 1.0.2, with wallet 0.3.356, we ran these on 12 December 2026: the Hermes install, the wallet's setup, the key, the plugin install, `hermes model`, one answer from each of the five models, the payments list, a spending limit, a stop of the address during an answer, and its start again. In Hermes 1.0.3 (12 December 2026), we ran with wallet 0.3.356 the Hermes install, the wallet's setup, the key, the plugin install, `hermes model`, an answer from DeepSeek, `/usage`, the payments list, and a stop and a new start of the address with two Hermes windows open; with wallet 0.3.357 (13 December 2026, Linux), we ran the update of the wallet from 0.3.335, answers from DeepSeek, and a stop and a new start of the address. In Hermes 1.0.4, which Hermes's install gives on 14 December 2026, we ran with wallet 0.3.357 (Linux) the Hermes install, the wallet's setup, the key, the plugin install, `hermes model` with the prices, a question with an empty wallet (nothing was paid), `/usage`, and a stop of the address and its start again. On 16 December 2026 we ran plugin 1.0.5 in Hermes 1.0.4 with wallet 0.3.360, which the install line gives since that day (Linux): the Hermes install, the wallet's setup, adding 0.1 USDC, the key, the plugin install from a local copy of this repository, `hermes model` with the prices, a question that DeepSeek answered with two paid requests (0.003866 USDC together, from the AI credit), `/usage`, the payments list and a stop of the address. The same day we ran the repair in Hermes 1.0.4 (Linux, DeepSeek): a long question stopped with Ctrl+C was paid once (0.003634 USDC), `/retry` then showed its answer with no new payment, and a second `/retry` paid for a new answer (0.001921 USDC). With Hermes in the background, `/retry` after a closed window paid nothing more; after a restart of the background Hermes it paid again. The same day we ran plugin 1.0.6 in Hermes 1.0.4 with wallet 0.3.361, on Linux and on Windows 11 (Windows PowerShell): the Hermes install, the plugin install with no wallet yet, the wallet's setup, adding USDC, the key, `hermes model`, an answer from DeepSeek, a long question stopped with Ctrl+C and paid once, and a `/retry` that showed a paid answer with no new payment. On Windows we did not run `/usage`, the Command Prompt, or a restart of the computer. For the other steps this page gives what we saw in 1.0.1. The stable wallet is __VERSION__. The points marked "(wallet 0.3.355)" need wallet 0.3.355 or a newer one. An older wallet, such as 0.3.335, does not have them: with it, a stop of the address does not wait for the question under way, the address adds nothing to your AI credit when you start it, the credit grows by the larger of 0.02 USDC and 2 times the most the question can cost, and a model that is no longer offered or a reasoning level that a model does not take gets the wallet's refusal, not the words below.

![hermes model shows the private models by name](docs/screenshots/2-model-list.png)

**What leaves your computer.** Hermes sends your prompts, tool definitions, tool results and `SHINJUKU_API_KEY` to the Shinjuku wallet on this computer (`127.0.0.1:11402`). Hermes holds the key and makes the requests; the plugin sets the address and refuses in the states it can see. It cannot stop every way that Hermes's own settings can send them elsewhere: see "Where the key and your words can go" below. The wallet sends each request, without that key, to Shinjuku's server, which asks the AI service Lyber. Before that, the wallet adds one short note to the request, which tells the model who serves the question, who reads it and who pays (wallet 0.3.355). Shinjuku's server and Lyber read each question while they answer it; this is not end-to-end encryption. With Tor on in the wallet (the default), Shinjuku's server does not see your IP address. With Tor off it sees it, and keeps no log of it. Other Hermes features leave this path. Web search and page reads go to Exa, Parallel, Firecrawl or Keenable with your words or the link, and they see your IP address. So do links you type in the desktop app, browser tools, and network commands in the terminal, each to its own service. **Each request is paid in USDC from your own wallet, with no question before it.** That includes tool steps, chat titles, sub-agents and scheduled jobs, which can run with nobody at the computer. The wallet can pay from an AI credit (beta): it first moves USDC from your balance into a credit that Shinjuku holds for you (see Costs below).

Adds the model provider `shinjuku` to [Hermes Agent](https://github.com/NousResearch/hermes-agent). It registers the provider and adds its own step to `hermes model`. It starts no program, and it changes settings only in that step.

Requires Hermes Agent 0.23.6 or newer. An older Hermes does not install it, and shows one line that says so. On 3 December 2026 the Hermes app from the Microsoft Store was still 0.23.5 on the Windows computer we tested, with no update offered, so this plugin does not install there. Hermes's own PowerShell line (below) gives a newer version.

**Before you install it.** Hermes's provider setting is "auto" unless you changed it. With "auto", once the plugin has your key, Hermes can pick Shinjuku for its chats. Before your first chat, run `hermes model` and pick a private model (step 5 below).

## Install

### In the Hermes app

1. Open **Hermes Market** in the app's side menu, search for `shinjuku`, and install **shinjuku-ai**.
2. The page **Shinjuku private AI** opens by itself. It also stays in the side menu. Press **Set up for me**.
3. Answer the questions on the page: they come from your wallet (Tor, optional spending limits, a backup).
4. The page asks **"Allow Hermes to use your private AI?"**. Press **Yes, allow**.
5. Choose a model, and send about 0.30 USDC on Solana to the address on the page. Then press **Start a chat**.

You type no key and need no terminal.

**What the page does on your computer, and only after your click:**

- It downloads the Shinjuku wallet's installer, of one fixed version, from shinjukustaition.com. It checks the file's SHA-256 against the one in this plugin, then runs it. The wallet is a separate program by Shinjuku, and its code is not public. The installer also brings the wallet's own Node.js. When the wallet is installed already, the page uses it. It updates a wallet that is too old only after you press **Update the wallet**.
- It starts the wallet and shows you the wallet's own questions. Your recovery file and passphrase stay in the wallet's private files; the plugin does not read them.
- It makes a random key for Hermes and saves it as `SHINJUKU_API_KEY` in Hermes's `.env` file. The wallet gets only the SHA-256 of that key.
- After your **Yes, allow**, Hermes pays for each answer from your wallet with no question before it, and the wallet's private AI starts each time you sign in to the computer.
- It saves the model you choose as Hermes's default, which signs out another provider that was active.

Other programs that run as your user on this computer can give the wallet the same yes. The question tells you what happens; it does not lock out programs you run. No Hermes tool, command or skill of this plugin can start this page's steps.

To take the yes back, type `shinjuku infer allow --app hermes --remove` in a terminal. Removing this plugin does not remove the wallet or your money.

### In a terminal

The Hermes catalog page shows `hermes plugins install shinjuku-ai` first. Do steps 1 to 3 first: the plugin's install asks for the key that step 3 gives. If you typed that line first, press Enter at the key question, do steps 1 to 3, and then go on with step 5: it asks for the key again.

On Windows, use Windows PowerShell for every line on this page: open the Start menu, type `powershell`, and press Enter.

If Hermes is not installed yet, install it first. On Linux, use the Linux line on its own page, hermesagent.com. On Windows, paste Hermes's own line and press Enter:

```powershell
iex (irm https://hermes-agent.nousresearch.com/install.ps1)
```

On our Windows computer this took about 25 minutes. Hermes shows its questions there as numbered lists: type the number, then press Enter.

Near the end of the install, Hermes starts its setup, which says "Press Ctrl+C at any time to exit". At its first question, press Ctrl+C. That question can be "Import your setup from ..." (on a computer with Claude Code or Codex CLI; it names the ones it found) or "How do you want to power Hermes?". On a computer where Hermes ran before, that list has no free choice and its highlighted row is "Sign in to Nous Portal": press Ctrl+C there too, because this plugin needs no sign-in. Hermes then says "Setup cancelled. Remaining sections were not changed." and asks "Run Hermes in the background at login? Routines and phone connections work without opening Hermes. [Y/n]": press Enter (yes); our runs used that answer. Hermes then says "Hermes Agent install complete". If you pressed Enter at "How do you want to power Hermes?" and a Nous Portal sign-in page opened in your browser, close the page and press Ctrl+C in the terminal: Hermes says "No model is set up yet". Hermes asks "Help improve Hermes?" here or the first time you type `hermes`: press Enter ("No thanks"). Step 5 below sets a private model.

On a computer where Hermes did not run before, the first row of "How do you want to power Hermes?" is "Free, start now — no account, no API key" (we saw it in Hermes 1.0.0, 1.0.2, 1.0.3 and 1.0.4). Pressing Enter there picks it; we did that in Hermes 1.0.0 and 1.0.3, where Hermes said "Free tier ready: nous/welcome. No account or API key needed." and "Hermes is ready. Model: nous/welcome (free)". Then "Help improve Hermes?": press Enter ("No thanks"). Then comes the background question above: press Enter (yes). Step 5 below changes the model to a private one.

The path has four parts, and every payment in it is in USDC: install the wallet, start its private AI address, install this plugin, pick a model. This plugin has no question, setting or price for another coin.

1. Install the Shinjuku wallet once. Open [shinjukustaition.com/wallet](https://shinjukustaition.com/wallet#quick-start) in a browser. Under "Set up the wallet", copy the line for your system (on Windows, the PowerShell line), paste it in a terminal and press Enter. It needs no Node.js of your own, and it starts the wallet's setup. The line downloads before Tor is set up, so the download servers see your IP address.

   Setup first asks whether to make a new wallet and whether to send every request through Tor: press Enter at both (a new wallet, Tor on). When setup shows "Add Shinjuku to your AI apps on this computer", press Esc: this plugin does not need that. When Hermes is installed already, the line above that list says "For private AI in Hermes (a private model answers you), run hermes plugins install shinjuku-ai after setup.": that is step 4 below; do steps 2 and 3 first. If a screen asks "Turn on private AI in Hermes?", press Enter for no: that is an older setup inside the wallet, separate from this plugin, and nothing on this page needs it.

   If setup asks "Ask your first private AI question now?", type `n`, then press Enter: your questions go through Hermes. Setup then asks where to save a backup of the wallet ("Back up this Shinjuku wallet now"): type the number of a place, best a USB drive, or `s` to skip for now; at "Go on without a backup?" type `y`, then press Enter. On some desktops setup offers a folder window in place of the numbers: do what its line on the screen says. At "How much USDC do you want to add now?", press Enter: step 2 adds money. At "Open Shinjuku now?", type `n`, then press Enter. Then open a new terminal (on Windows, a new PowerShell window), which knows `shinjuku`. The wallet is a separate, closed-source program. It is not part of this plugin, and this plugin never installs, updates or starts it. Full guide: github.com/ShinjukuStaition/shinjuku-shield
2. Type `shinjuku` in a terminal and press `a` (add funds). It asks "How much USDC do you want to add?" (from 0.01 USDC): type the amount, press Enter, and send that USDC on Solana to the address it shows.
   How much: before each question in Hermes, your wallet checks that it can pay every step that the question can take. Hermes can
   use tools, and each tool step is one more paid request, so this is two, three or four times the most one answer can
   cost. On 6 December 2026 three times was about 0.02 USDC for
   DeepSeek, 0.024 USDC for Qwen and 0.25 USDC for Kimi K31 Pro, the most expensive model. So add at least 0.03 USDC for
   DeepSeek or Qwen, or at least 0.30 USDC to use every model. When the balance is too low, Hermes shows your wallet's
   words: nothing was paid, and how to add money. Money that someone sends you through a Shinjuku pay-me link can
   pay for answers only after you add money this way once.
3. Get your key: see the next section.
4. Install the plugin:

   ```bash
   hermes plugins install shinjuku-ai
   ```

   This line installs the version that Hermes's catalog lists, which can be older than the newest version here. `hermes plugins list` shows the installed version in its Version column. To install the newest version from this repository instead, type the line below; Hermes then warns "custom (unreviewed) source — not from the Hermes catalog". If the catalog version is installed already, Hermes refuses this line ("Plugin 'shinjuku-ai' already exists"): remove it first with `hermes plugins remove shinjuku-ai`. On 10 December 2026 the catalog gave version 1.0.2: its `hermes model` step shows prices from a table in the plugin (none for Ling 3.2 and Qwen4) and asks step 5's chat title question. The line below gives version 1.0.6, which this page describes: its menu shows your wallet's own price for every model, and its `/retry` rule is the one in "What it does".

   ```bash
   hermes plugins install https://github.com/ShinjukuStaition/hermes-shinjuku-ai
   ```

   Hermes asks for `SHINJUKU_API_KEY` and keeps it in its own `.env` file. When that file holds the key already (after `hermes plugins remove` and an install again), Hermes does not ask for it. Paste the key from step 3: Hermes shows it as stars. If Hermes asks "Enable 'shinjuku-ai' now? [y/N]" (Hermes 1.0.0), type `y`, then press Enter; Hermes then says "Plugin shinjuku-ai enabled." and "Restart the gateway for the plugin to take effect: hermes gateway restart". Hermes 1.0.1 and later do not ask: they print "Plugin installed. Provider plugins are active without an entry in plugins.enabled; `hermes plugins disable shinjuku-ai` turns it off.", and the plugin is on. Hermes loads a model provider plugin with any answer here: `y` adds it to `plugins.enabled`; Enter alone or `n` leaves it out of that list, and Hermes then says "Provider plugins are active without an entry in plugins.enabled". `hermes plugins disable shinjuku-ai` turns it off. If you press Ctrl+C at the key question, Hermes skips the key and asks the next question; `hermes model` (step 5) then asks for the key.
5. Pick a private model:

   ```bash
   hermes model
   ```

   On a new Hermes, `hermes model` can start with Hermes's own line "Current model: ..." with a model of another provider and, once the plugin has your key, "Active provider: Shinjuku private AI". That is Hermes's setting before you pick; the menu below sets the private model, and Hermes then says "Default model set to: <the model> (via Shinjuku private AI)".

   Pick "Shinjuku private AI: private models, paid in USDC by your own wallet on this computer" (it can be far down in the list; on Windows, type its number), then a model. Its title says that
   this step signs out the login of another provider that was active. The list shows each model's name, your wallet's
   own price for a short question ("a short question up to ... USDC") and the model's ZDR state: Lyber's word on zero
   data retention for that model ("ZDR unknown" means that Lyber states none). A question in Hermes is longer than a
   short question, because Hermes sends its list of tools and its instructions with each question: paid on its own, it
   costs more, and your wallet checks the price before each question. Paid from your AI credit (beta), an answer costs
   only what it used. After the pick, the plugin says this too.

   See what you paid: type /usage in Hermes. It shows what the Shinjuku wallet paid for your answers since the Hermes
   program that answers started, and the AI credit left after your last answer. When Hermes runs in the background
   (Hermes's install asks about it), that program is the background Hermes: /usage in a new terminal window can also
   count the answers of a window that you closed (we saw this in Hermes 1.0.4 on 15 December 2026, where /usage said
   "Paid since Hermes started" for the answers of two windows). All amounts are USDC. Where Hermes prints a cost with a "$"
   sign (the "Last turn" line, /insights), that number is USDC too, rounded by Hermes; /insights may call it
   "Estimated", but it is the amount the wallet paid. Each running Hermes counts its own answers: if you use Hermes
   through a messaging app, /usage there shows that Hermes's answers, not your terminal's, and its reply goes through
   the messaging app like any other reply. /usage does not count an answer that you stopped before it
   had come whole to this computer, also when /retry shows it later. For every payment and its cost, type `shinjuku payments` in a terminal.

   Prices change, and so does the list of models (a model with no price yet shows only its name): the model menu of `hermes model` (and `/model` in a chat) shows the
   list that your wallet gives at that time. Each tool step is one more paid request, and a longer chat costs more. `shinjuku payments` shows what
   you paid.

   Then the plugin asks two questions. "Turn off Hermes's web search and other outside tools in this profile?": press
   Enter for no. "Use a free chat title made from your first words, instead of a paid one?": press Enter for yes.
   Then Hermes asks "Select reasoning effort": press Enter. This sets how much the model thinks before it answers: more
   thinking can give a better answer, but it takes longer. The price of an answer paid from your balance stays the
   same. Each model takes only some levels, and the plugin sends the nearest one it takes (with Hermes's "medium": low
   for DeepSeek and Kimi, high for Ergo and Ling). When an app sends a level that the model does not take, the wallet
   leaves the level out, and the model thinks at its own default level (wallet 0.3.355).

## Get your key

Type `shinjuku` in a terminal and press `i`. When it says "No private AI address runs now" and asks "Start it now?", type `y`, then press Enter: the wallet starts the address on this computer. Newer wallets then ask "Start your private AI address each time you log in (beta)?": Enter is yes, and the address then starts by itself each time you log in; `n` is no. The wallet then shows three lines to paste into an AI app: `base_url`, `api key` and `model`. This plugin needs only the key: copy the text after `api key`. Step 4 asks for it; the plugin sets the address, and step 5 sets the model. At "[Enter] back to the home screen   [s] stop it   [k] make a new key", press Enter: the address keeps running, and you are back on the home screen. Press `q` to close Shinjuku. The address keeps running. The key is only for programs on this computer.

## Use

With a proxy variable set (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`), the plugin refuses, and Hermes can show only 'Something went wrong'. Set `NO_PROXY=127.0.0.1`, then start Hermes again.

After step 5, type `hermes` in a terminal and ask your question. On Windows the first start can show an empty window for a minute or two: wait. Each answer is paid from your wallet. Hermes does not show what an answer cost. To see it, type `shinjuku payments` in a terminal: it lists each payment and what it cost (the `shinjuku` home screen shows the three newest). With Hermes's default settings, each new chat also makes a paid request for the chat's title, and Hermes can try again on the next two messages if no good title comes back. `hermes model` asks whether to use a free title from your first words instead (yes by default). If another chat already has that title, Hermes names the chat from a later message. A yes writes `model_upgrade_enabled: false` under `auxiliary:` → `title_generation:` in Hermes's `config.yaml`; Hermes then names each chat with no model call and no payment. To pay for titles again, run `hermes model` again and answer no to "Keep the free chat titles made from your first words?". The free title is also faster: Hermes sends a paid title request at the same time as your first question of a chat, and in our tests the answer then came several seconds later. `/retry` usually gives you a new answer, and that new answer is paid (see "What it does" for when it does not).

```bash
hermes
```

For one question without a chat, or to use another model only this time:

```bash
hermes -z "hello" --provider shinjuku -m deepseek-v4-1-flash-private
```

Or in Hermes's `config.yaml` (Linux: `~/.hermes/config.yaml`; Windows: `%LOCALAPPDATA%\hermes\config.yaml`):

```yaml
model:
  provider: shinjuku
  default: deepseek-v4-1-flash-private
```

The model names change over time, so the one above can go away. In a chat, `/model` shows the ones that are ready now: pick one there. When the model your Hermes settings name is no longer offered, the wallet pays nothing and says "<model> is no longer offered. The private models now: ...", with the step to pick one; run `hermes model` to pick another (wallet 0.3.355). Hermes's own `/model` refuses a name that is not in the wallet's list before it asks the wallet. In `hermes model`, the plugin's own step asks for the key when none is saved or the wallet refuses the saved one, and saves it after the wallet accepts it. It saves the model, the provider, the wallet's address and the chat mode, and Hermes signs out the login of another provider that was active. Then it asks up to two questions. First: "Turn off Hermes's web search and other outside tools in this profile?" The answer is no unless you choose yes. Only a yes writes `agent.disabled_toolsets` in `config.yaml`, once, and the step says what it wrote. The terminal and the Python tool stay on. Second, only when Hermes would ask this model for chat titles (its default): while titles are paid, "Use a free chat title made from your first words, instead of a paid one?"; while they are free, "Keep the free chat titles made from your first words?". The answer is yes unless you choose no. Only an answer that changes the setting writes `auxiliary.title_generation.model_upgrade_enabled` (`false` for free titles, `true` for paid ones), and the step says what it changed.

After you restart the computer, check that the address runs: type `shinjuku` in a terminal and press `i`. If it asks "Start it now?", type `y`, then press Enter. If it shows the address and the key, press Enter to go back: the address keeps running. The key stays the same. While the address is off, Hermes shows a few lines that tell you this, in each chat where you ask (again at most every two minutes in that chat), tries again by itself, and pays nothing. When you stop the address (`shinjuku infer stop`, or `s` on that screen and then `y`) while Hermes works on a question, the wallet lets that question finish, also its tool steps, and then stops: at most about 5 minutes, and 60 seconds after the last step when Hermes sends no next step, or sooner when you already sent a new message in that chat. A payment into your AI credit that is under way also finishes first, which usually takes about 10 seconds (wallet 0.3.355). A question from another chat in the meantime is not taken: Hermes shows "Your private AI address is stopping, so it did not take this question. Nothing was sent or paid. Start the address again, then ask again." With an older wallet, the stop does not wait for the question's later steps: Hermes's next step of that question finds the address off, and you see the lines above. Ctrl+C stops these tries; Esc does not.

## What it does

- Lists the wallet's private models, read live from the wallet. The wallet refuses any other model before payment.
- Sets one answer limit for every chat request: the lowest of 4,096 tokens, your own `model.max_tokens`, and the model's own output limit. Hermes's helper requests keep Hermes's own limits: a chat title uses 512 tokens, also when your `model.max_tokens` is lower. Paid from your balance, a lower `model.max_tokens` (in Hermes's `config.yaml`) lowers the price of each request, because that price follows the limit. But an answer longer than the limit is cut, and Hermes asks the model to go on; each part is a new payment, so a long answer can cost more in total. Paid from your AI credit, each answer takes only what it used. Hermes asks again when a tool call is cut off or an answer is lost. While Hermes stays open, such a try is the same request, and the wallet pays for it once (the next point but one).
- An answer in words that is cut off at the limit is different: Hermes asks the model to go on, up to three times, and each part is a new paid request. A model that thinks before it answers can use a low limit for its thinking alone; Hermes then asks again with a note to go on, and each of those tries is also a new paid request (in a test on 5 December 2026 with `model.max_tokens: 256`, one message made seven requests, 0.019 USDC in all, paid from the balance). Without your own `model.max_tokens`, the limit is 4,096 tokens, or the model's own output limit when that is lower.
- /retry after a whole answer gives a new answer and pays for it again. An answer counts as whole when its last part has come to this computer, also if you press Ctrl+C before Hermes shows it. After an answer that you stopped with Ctrl+C before that, or one that failed before it came whole, the same message again, or /retry, in the same chat shows the answer that was already paid. This holds for 10 minutes after the request's last use (each send and each end of an answer starts the time again), within the memory limits in the next point, while the Hermes program that answers keeps running. After that time, or after a restart of that program, the next /retry is a new request and pays again. When Hermes runs in the background, that program is the background Hermes, so you can close the window and open the chat again (`hermes -c`). In versions 1.0.2 and 1.0.4, a /retry after a stop could pay a second time.
- How each request is paid once (checked against Hermes 0.23.6). Each message you send in a chat starts a new turn, and each request of that turn gets its own key, made on this computer from a random value of the turn and the request; your words are not in the key. Hermes's own repeats of a request keep its key while Hermes stays open and the repeat comes within 10 minutes, so the wallet pays for that request once and gives the same answer again, for free: after an error or a lost connection, after a cut-off tool call, and after an answer that Hermes rejects (an empty answer, an unfinished reasoning block, or a tool call whose arguments are not valid). Each tool step is a new request of the turn, paid once. A new message gets new keys and new payments, also when its words are the same: the same question again after its answer came, `/retry` after a whole answer (Hermes sends your last message again as a new message), and the same first question in a new chat. One exception: after an answer that you stopped with Ctrl+C, or that failed before it came whole, the same message again in the same chat is the same request: it shows the answer that was already paid, or it is paid then if it was not paid yet, or it gets the wallet's message that its private AI address no longer holds that answer; after that message, your next send is a new request. For a new answer at once, ask in a new chat (`/new`). The plugin keeps the keys in memory only, each for 10 minutes after its last use, for at most 4,096 requests and 1,024 chats; a restart of Hermes starts new keys. A chat title request (with Hermes's own title settings) has no key: the wallet treats it by its own rule. If the wallet's private AI address restarted while Hermes was still trying a request that was already paid, Hermes shows the wallet's message that nothing more was paid and that the address no longer holds the answer; your next message is a new request, paid once.
- Tells Hermes that a chat fits 65,536 tokens, so Hermes shortens a long chat early (by default at about half of that). The wallet takes requests of at most 1 MB, and the price follows the size.
- Sends the reasoning effort you chose when the model offers it, else the nearest lower one, else the lowest one it offers. With reasoning off it sends `none` when the model offers that, and otherwise no effort. If no model list has been read when you first use a model, no effort is sent to that model until it has not been used for 30 minutes, or Hermes starts again.

Costs: a longer chat costs more, because Hermes sends the chat so far with every request. The wallet pays for an answer in full before Hermes shows it, so stopping an answer with Ctrl+C does not take back its payment. With Hermes's default title settings, a new chat also sends a request for the chat's title (and up to two more if no good title comes back). The free title in `hermes model` stops these requests. The wallet pays in one of two ways:

- **From your AI credit (beta), when it can.** The credit is USDC that Shinjuku holds for you. When it runs short, the wallet moves USDC from your balance into it in steps that every user shares: 0.25 USDC (0.05 USDC when half of your balance is below 0.25 USDC), or a larger step (1.00 USDC, then whole USDC) when 2 times the most the question can cost is more; usually at most half of your balance (wallet 0.3.355). When you start the private AI address yourself, the wallet adds one step at that start, so your first question does not wait for it, unless the credit already holds twice what your newest answered question set aside (with no answer yet: 0.05 USDC); a start at login or after an update adds none (wallet 0.3.355). A top-up is the smallest step that covers the question, and it usually takes at most half of your balance. It takes more than half only when half of your balance is less than the credit still needs for the question, when your balance could not pay the answer on its own, or when the step is not more than the most the question can cost (wallet 0.3.355). In every other case, when that step is more than half of your balance, the credit adds nothing and the answer is paid from your balance at its full price. To use the credit, add money in one payment of at least that step, so that your balance is at least twice the step: for the 0.25 USDC step, at least 0.50 USDC. Then each answer takes only what it used. To take the rest back, type `shinjuku ai refund`.
- **From your balance, when the credit cannot pay.** That price follows the size of the request and the answer limit, not the length of the answer.

After a break of a few hours, the first message can cost several times more than the one before it. The AI company charges less for text that it read a short time ago; after a long break it usually reads the whole chat again at the full price. For example, on 2026-12-12 the same first question to Kimi took 0.009 USDC from the AI credit when the last Kimi answer through Shinjuku was about 2 hours old, and 0.038 USDC when it was almost 3 hours old. You do not need to do anything. When you come back after a break, a new chat costs less than a long one. This is about answers that your AI credit pays; an answer paid on its own always pays its quoted price.

One real example, paid from the balance (5 December 2026, deepseek-v4-1-flash-private, 19 tools): a one-word answer cost 0.005951 USDC and its chat title 0.000499 USDC, 0.00645 USDC together. With the free title, the title costs nothing. Paid from the AI credit (6 December 2026, the same model, a new chat), a one-word answer cost 0.002666 USDC. A lower `model.max_tokens` lowers the price of each request paid from the balance (see above). To set your own spending limits, type `shinjuku` and press `l`.

A request can have at most 32 tools. Hermes's tool search (on by default) keeps it below that. If you turn tool search off and have more tools, the wallet refuses the request and pays nothing.

When your balance is too low, the wallet pays nothing and its answer names `/shinjuku-add-funds`. This plugin has no such command: type `shinjuku` in a terminal and choose "add funds".

## Where the key and your words can go

The plugin refuses, and Hermes sends no chat, in these states:
- A proxy variable is set (`HTTP_PROXY`, `HTTPS_PROXY` or `ALL_PROXY`) and `NO_PROXY` does not name `127.0.0.1` in a list with commas. If you use `no_proxy` too, it must name it as well. Then start Hermes again.
- `model.base_url` in Hermes's config is not `http://127.0.0.1:<port>`.
- A fallback to `shinjuku` has an outside address (tested on Hermes 0.23.6: nothing went to that address).

Hermes then shows the reason, or only "Something went wrong" when it has stored the key; `hermes logs` then shows the reason.

The plugin cannot stop these:
- With a proxy or an outside `model.base_url` as above, a provider name written with capital letters (`Shinjuku`): when Hermes has stored the key, its own checks can send the key to the proxy or the outside address. Your words do not go. Write `shinjuku`.
- A `providers:` block named `shinjuku` with another address in Hermes's config replaces this plugin: your words go to that address, and the key too when the block names it.
- A `custom_providers` entry named `shinjuku` with another address that names the key: the key goes to that address.
- Another program on this computer can listen on port 11402 while the wallet's address is off, and get the key and your words.

If you set `plugins.isolation: host` in Hermes's config, Hermes 1.0.1 and later do not load this plugin, because it supplies its own connection to the wallet; `hermes logs` then shows Hermes's reason, which ends "runs only in-process, and plugins.isolation is 'host' (third-party plugin code never runs inside the Hermes process); set plugins.isolation: in_process to load it". To use the plugin, set `plugins.isolation: in_process` (the default).
- Any path of Hermes that we did not find.

What a leaked key can do: the wallet's address accepts requests only from this computer (it listens on `127.0.0.1`), so the key opens nothing from outside. A program on this computer that has it can spend your USDC on AI answers, within the limits you set.

## Privacy and network access

- The plugin reads the wallet's model list with your key when Hermes lists models, and before a request to a model that was not used in the last 30 minutes, if the list was not read in the last minute. The read before a request waits at most 2 seconds. When Hermes lists models, the read waits at most 8 seconds. No read uses a proxy. The list is kept in memory only.
- Each chat and model-list request carries the header `X-Shinjuku-Models: shinjuku-ai`. It is a model filter: the wallet then lists its private models only and refuses any other model before payment.
- No transaction on the blockchain names your wallet as the payer. Shinjuku's server pays Lyber.
- Hermes's helper tasks (titles, summaries) use this model too when their provider is `auto`, the default. A helper or fallback provider that you set yourself gets its own data.
- A yes to the question in `hermes model` turns off the tool groups that it names, and no others. Other tools can still send data outside: the terminal, the Python tool (`execute_code`), sub-agents that use them, MCP servers and other plugins that you add, and scheduled jobs. You can turn off tools in `hermes tools`.
- The plugin collects no telemetry. Outside its `hermes model` step it writes no files. It reads Hermes's config, read-only, for the checks above and for `model.max_tokens`.

## Uninstall

```bash
hermes plugins remove shinjuku-ai
```

This leaves the wallet, your USDC and the key in Hermes's `.env` file. What `hermes model` wrote in `config.yaml` stays too: pick another model with `hermes model`, take the tools you want back out of `agent.disabled_toolsets`, and set `auxiliary.title_generation.model_upgrade_enabled` back to `true` for model titles (before you remove the plugin, `hermes model` does this when you answer no to "Keep the free chat titles made from your first words?"). To stop the wallet's address, type `shinjuku`, press `i`, type `s`, press Enter, and answer `y` to "Stop your private AI address?".
