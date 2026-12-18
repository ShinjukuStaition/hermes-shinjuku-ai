# Shinjuku private AI for Hermes Agent

![Shinjuku: private AI models in Hermes](docs/hermes-ai-card.png)

Private AI models in Hermes, paid per question in USDC from your own Shinjuku wallet on this computer: no account and no card. USDC is a digital dollar: 1 USDC is worth about 1 US dollar. Our short first questions to DeepSeek (V4.1 Flash) in Hermes cost 0.003 to 0.007 USDC each in December 2026.

For Linux and Windows, with Hermes Agent 0.23.6 or newer. This plugin's setup runs on Linux and Windows only. We did not test it on macOS.

**What this plugin does on your computer.** It registers the model provider `shinjuku`. At the install and when Hermes starts, it starts no program and changes no setting. After you press **Set up for me** on its page in the Hermes app, or say yes in `hermes model`, it installs the Shinjuku wallet, starts it, and, after your yes, lets Hermes pay from it. The wallet is a separate program by Shinjuku. It holds your money, and its code is not public.

**What leaves your computer.** Hermes sends your prompts, tool definitions, tool results and `SHINJUKU_API_KEY` to the Shinjuku wallet on this computer (`127.0.0.1:11402`). Hermes holds the key and makes the requests; the plugin sets the address and refuses in the states it can see. It cannot stop every way that Hermes's own settings can send them elsewhere: see "Where the key and your words can go" below. The wallet sends each request, without that key, to Shinjuku's server, which asks the AI service Lyber. Before that, the wallet adds one short note to the request, which tells the model who serves the question, who reads it and who pays (wallet 0.3.355). Shinjuku's server and Lyber read each question while they answer it; this is not end-to-end encryption. With Tor on in the wallet (the default), Shinjuku's server does not see your IP address. With Tor off it sees it; Shinjuku states that its server keeps no log of it. Other Hermes features leave this path. Web search and page reads go to Exa, Parallel, Firecrawl or Keenable with your words or the link, and they see your IP address. So do links you type in the desktop app, browser tools, and network commands in the terminal, each to its own service. **Each request is paid in USDC from your own wallet, with no question before it.** That includes tool steps, chat titles, sub-agents and scheduled jobs, which can run with nobody at the computer. The wallet can pay from an AI credit (beta): it first moves USDC from your balance into a credit that Shinjuku holds for you (see Costs below).

## Install

### In the Hermes app

On Linux, Hermes has no app to download. Install Hermes, then type `hermes desktop`: it builds the app and opens it. On Ubuntu, type `sudo apt install build-essential` first; without it, the build stops with "not found: make". At the end, the build asks for your computer's password: that is Hermes's own step for its app window. We tested this page on Windows 11 and on Ubuntu 24.04.

1. Open **Hermes Market** in the app's side menu, search for `shinjuku`, and install **shinjuku-ai**. Hermes's plugin list holds version 1.0.2 of this plugin today, for Linux only, which asks you for a key. On Windows, or for the newest version (1.2.0, no key to type), install it in a terminal by its repository name: `hermes plugins install ShinjukuStaition/hermes-shinjuku-ai`. Hermes then shows "custom (unreviewed) source"; that is normal for this line.
2. The page **Shinjuku private AI** opens by itself. It also stays in the side menu. Press **Set up for me**. The wallet installs and starts.
3. Answer the wallet's questions on the page: Tor (on is the default), optional spending limits, and your own wallet address (optional).
4. The page asks **"Allow Hermes to use your private AI?"**. Press **Yes, allow**.
5. Choose a model.
6. Choose where to save a backup of the wallet. A USB stick is best.
7. Send about 0.30 USDC to the address on the page. Choose the network Solana when you send: on another network the money does not arrive. The page goes on when the money is in your wallet.
8. Press **Start a chat**.

You type no key and need no terminal.

If you installed the plugin in a terminal, or updated it from an older version, Hermes keeps its page in the app off until you turn it on: open **Hermes Market** → **Installed**, and turn on **shinjuku-ai** (Shinjuku private AI). The page then opens.

### In a terminal

```bash
hermes plugins install shinjuku-ai
hermes model
```

Hermes's plugin list still holds version 1.0.2 of this plugin, for Linux only, which asks you for a key. On Windows, or for the newest version (1.2.0, no key to type), install it by its repository name: `hermes plugins install ShinjukuStaition/hermes-shinjuku-ai`. Hermes then shows "custom (unreviewed) source"; that is normal for this line.

In `hermes model`, choose **Shinjuku private AI** (on Windows, type its number). When this computer has no Shinjuku wallet, or one that is too old, the step asks before it installs or updates it. Then the wallet asks its own questions in the same window: its setup, and "Allow Hermes to use your private AI?". Then you pick a model, and the step asks about outside tools and free chat titles. Last, Hermes asks for the reasoning effort: press Enter to keep it. The wallet's setup offers to add money. To add it later, type `shinjuku` and press `a`. Then type `hermes`.

On Windows, use Windows PowerShell for these lines. The question of the wallet needs a terminal: without one, nothing changes.

### What the setup changes

- **It downloads a program and runs it.** The file is the Shinjuku wallet's installer, of one fixed version, from shinjukustaition.com. The plugin checks its SHA-256 against `installer.json` in this plugin before it runs. The installer brings the wallet and its own Node.js. Linux: `~/.local/share/shinjuku`, with the command in `~/.local/bin`. Windows: `%LOCALAPPDATA%\Shinjuku`. This download comes before Tor is set up, so shinjukustaition.com and nodejs.org (for Node.js) see your IP address.
- **The installer adds the folder of the `shinjuku` command to your PATH.** Windows: your user PATH, not the computer's PATH. Linux, only when `~/.local/bin` is not in your PATH yet: one line in your shell's start file. For bash that is `~/.bashrc` and your login file (the first that exists of `~/.bash_profile`, `~/.bash_login` and `~/.profile`); for zsh `.zshrc`; for fish `config.fish`; for another shell `~/.profile`. On Windows, when an older copy of Shinjuku from npm is there and the installer runs in a terminal, it asks "Remove the npm copy? [Y/n]" and removes it only after your yes.
- **The wallet's setup downloads more programs and runs them.** They are compiled programs from Shinjuku (ten today). The wallet runs them on your computer to make the proofs for its private payments. They come from shinjukustaition.com, in one set with their data files. On Windows they carry a signature of Shinjuku Staition LLC; on Linux they have no signature. The wallet checks each file against the set's list of SHA-256 values, and that list against one SHA-256. Setup then starts each program once to see that it runs. The wallet holds the SHA-256 of one set. It also accepts a newer set that Shinjuku's signed release list names, for example after an upgrade of the payment program on Solana; it checks that signature with a key that it holds. So `installer.json` fixes the installer and the wallet, and not every later set of these programs.
- **A wallet that is installed already stays as it is.** When it is too old for the setup's question (before 0.3.363), the setup asks before it updates it. When your Hermes already uses it with a pasted key, nothing updates it. This plugin asks every wallet to pay in USDC. Wallets before 0.3.365 still hold older code of their own Hermes setup for paying in Shinjuku's token; this plugin does not use it. To update your wallet, run the install line from https://shinjukustaition.com/wallet again.
- **With Tor on, the wallet downloads Tor.** It comes from the Tor Project (archive.torproject.org), which sees your IP address then. The wallet checks the file against a SHA-256 that it holds before it uses it.
- **On a network that blocks Tor, the wallet uses a Tor bridge by itself.** The bridge sees your IP address, and not what you open. Tor is slower there. So setup asks if its public files (the programs above and their data, about 225 MB on Windows and 205 MB on Linux) may come straight from Shinjuku's site. With a yes, Shinjuku's server sees your IP address for that download, and nothing about your wallet. With a no, or no answer, they come over Tor, and that can take an hour or more. In a terminal, setup can also ask about Snowflake, another way into Tor: a volunteer's computer and the servers that find it then see your IP address. The wallet never turns Tor off by itself.
- **It starts the wallet.** The wallet gets none of Hermes's keys. Your recovery file and passphrase stay in the wallet's private files, and the plugin does not read them.
- **It makes a random key for Hermes** and saves it as `SHINJUKU_API_KEY` in Hermes's own `.env` file, only after your yes. The wallet gets only the SHA-256 of that key.
- **After your yes, Hermes pays for each answer from your wallet with no question before it.** The wallet's private AI address starts then. Where your computer supports it, the same yes also makes it start each time you sign in, unless you said no to that before.
- **It changes Hermes's settings:** the default model, its provider, the wallet's address and the chat mode (Hermes then signs out another provider that was active); free chat titles, on unless you change it; and the outside tools, only when you choose to turn them off.

**Who can give this yes.** The wallet takes the yes from the page or from its own question in a terminal. Every other program that runs as your user on this computer can give it the same yes. That includes a model in Hermes that uses Hermes's terminal tool: it can type `shinjuku infer allow ... --yes` itself. Another app plugin that you turned on has the same power: Hermes runs app plugins with the app's full rights, so such a plugin can also press the buttons of this page. The question tells you what happens; it is not a lock against programs that you run. No tool, command or skill of this plugin gives the yes.

An update from an older version changes nothing in your setup: the key that you pasted and your model stay, and the next question works as before. Hermes asks once "Apply this update? [y/N]", because the page in the app is new. Type `y`. Enter keeps the old version.

**To take the yes back**, type `shinjuku infer allow --app hermes --remove` in a terminal. For another Hermes profile, the name is `hermes-<profile>`. Hermes then says that its API key was rejected. You need no new key: to use your wallet again, open **Shinjuku private AI** in the app and press **Allow Hermes again**, or run `hermes model`.

If you pasted the wallet's own key with an older version of this plugin, that line does not end Hermes's access. Make a new key instead: type `shinjuku`, press `i`, type `k`, press Enter, and answer `y` to "Make a new key now?". This ends the access of every app and program that has the old key.

## Use

With a proxy variable set (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`), the plugin refuses, and Hermes can show only 'Something went wrong'. Set `NO_PROXY=127.0.0.1`, then start Hermes again.

In the app, press **Start a chat**. In a terminal, type `hermes` and ask your question. On Windows the first start can show an empty window for a minute or two: wait. Each answer is paid from your wallet. Hermes does not show what an answer cost. To see it, type `shinjuku payments` in a terminal: it lists each payment and what it cost (the `shinjuku` home screen shows the three newest). With Hermes's default settings, each new chat also makes a paid request for the chat's title, and Hermes can try again on the next two messages if no good title comes back. The page in the app and `hermes model` offer a free title from your first words instead (on by default). If another chat already has that title, Hermes names the chat from a later message. A yes writes `model_upgrade_enabled: false` under `auxiliary:` → `title_generation:` in Hermes's `config.yaml`; Hermes then names each chat with no model call and no payment. To pay for titles again, run `hermes model` again and answer no to "Keep the free chat titles made from your first words?". The free title is also faster: Hermes sends a paid title request at the same time as your first question of a chat, and in our tests the answer then came several seconds later. `/retry` usually gives you a new answer, and that new answer is paid (see "What it does" for when it does not).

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

The model names change over time, so the one above can go away. In a chat, `/model` shows the ones that are ready now: pick one there. When the model your Hermes settings name is no longer offered, the wallet pays nothing and says "<model> is no longer offered. The private models now: ...", with the step to pick one; run `hermes model` to pick another (wallet 0.3.355). Hermes's own `/model` refuses a name that is not in the wallet's list before it asks the wallet. In `hermes model`, the plugin's own step asks the wallet again when no key is saved or the wallet refuses the saved one; you type no key. It saves the model, the provider, the wallet's address and the chat mode, and Hermes signs out the login of another provider that was active. Then it asks up to two questions. First: "Turn off Hermes's web search and other outside tools in this profile?" The answer is no unless you choose yes. Only a yes writes `agent.disabled_toolsets` in `config.yaml`, once, and the step says what it wrote. The terminal and the Python tool stay on. Second, only when Hermes would ask this model for chat titles (its default): while titles are paid, "Use a free chat title made from your first words, instead of a paid one?"; while they are free, "Keep the free chat titles made from your first words?". The answer is yes unless you choose no. Only an answer that changes the setting writes `auxiliary.title_generation.model_upgrade_enabled` (`false` for free titles, `true` for paid ones), and the step says what it changed.

After the setup, the wallet's private AI address also starts when you sign in to the computer, where the computer supports it and you did not say no to it. To check that it runs, type `shinjuku` in a terminal and press `i`. If it asks "Start it now?", type `y`, then press Enter. If it shows the address and the key, press Enter to go back: the address keeps running. The key stays the same. While the address is off, Hermes shows a few lines that tell you this, in each chat where you ask (again at most every two minutes in that chat), tries again by itself, and pays nothing. When you stop the address (`shinjuku infer stop`, or `s` on that screen and then `y`) while Hermes works on a question, the wallet lets that question finish, also its tool steps, and then stops: at most about 5 minutes, and 60 seconds after the last step when Hermes sends no next step, or sooner when you already sent a new message in that chat. A payment into your AI credit that is under way also finishes first, which usually takes about 10 seconds (wallet 0.3.355). A question from another chat in the meantime is not taken: Hermes shows "Your private AI address is stopping, so it did not take this question. Nothing was sent or paid. Start the address again, then ask again." With an older wallet, the stop does not wait for the question's later steps: Hermes's next step of that question finds the address off, and you see the lines above. Ctrl+C stops these tries; Esc does not.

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
- The choice to turn off outside tools turns off the tool groups that it names, and no others. Other tools can still send data outside: the terminal, the Python tool (`execute_code`), sub-agents that use them, MCP servers and other plugins that you add, and scheduled jobs. You can turn off tools in `hermes tools`.
- The plugin collects no telemetry. Outside its page in the app and its `hermes model` step it writes no files. It reads Hermes's config, read-only, for the checks above and for `model.max_tokens`.

## Uninstall

```bash
hermes plugins remove shinjuku-ai
```

This leaves the wallet, your USDC, the wallet's yes for Hermes and the key in Hermes's `.env` file. To end the yes, type `shinjuku infer allow --app hermes --remove`. To remove the wallet's program, type `shinjuku uninstall`: it asks first, and it keeps your wallet folder with your keys and your money. What the setup wrote in `config.yaml` stays too: pick another model with `hermes model`, take the tools you want back out of `agent.disabled_toolsets`, and set `auxiliary.title_generation.model_upgrade_enabled` back to `true` for model titles (before you remove the plugin, `hermes model` does this when you answer no to "Keep the free chat titles made from your first words?"). To stop the wallet's address, type `shinjuku`, press `i`, type `s`, press Enter, and answer `y` to "Stop your private AI address?".

On Windows, Hermes's own uninstall (`hermes uninstall`) can stop with "Uninstall did not finish" and leave Hermes's folder `%LOCALAPPDATA%\hermes` (about 3 GB). Close Hermes, then delete that folder yourself.
