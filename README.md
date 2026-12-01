# Shinjuku private AI for Hermes

**Beta, in testing.** This plugin is new and its full test by a new user has not passed yet. Expect changes.

This plugin makes a private AI model the main model of Hermes. Your Shinjuku wallet on this computer pays for each
answer privately, from your AI credit or your private balance, over Tor by default. You need no AI account and no AI key.

## What you need first

- **Hermes 0.23.3 or newer.** Install it from Nous Research's own page:
  https://hermes-agent.nousresearch.com/docs/getting-started/installation
- **Git.** The Hermes app needs Git to install a plugin. On Windows, download Git for Windows from
  https://git-scm.com/download/win, run it with its default choices, then close Hermes and open it again. On Linux,
  install Git from your system's packages.
- **Node.js 22.21 or newer, or 24.** Below 22.23.4 or 24.22.1 the wallet works but asks you to update, because those
  versions have known security faults. Download it from https://nodejs.org/en/download. The wallet runs on Node.js.
- **The Shinjuku wallet.** Tor is on by default, and then Shinjuku's server does not see your IP address. If you
  answer no to "Use Tor?", the private AI still works, but Shinjuku's server sees your IP address (it keeps no log of
  it), and the first answer says so.
  - Linux, in a terminal: `npm install -g shinjuku`, then `shinjuku setup`.
  - Windows, in PowerShell or Command Prompt: `npm.cmd install -g shinjuku`, then `shinjuku.cmd setup`.

  Answer yes to "Use Tor?" to hide your IP address. The first line downloads the wallet directly from npm, before setup asks about Tor, so
  npm sees your IP address for it. On Linux, when the wallet cannot start Tor itself, it shows the one command that
  starts Tor.
- **USDC in your private balance.** Type `shinjuku` in a terminal (`shinjuku.cmd` on Windows) and choose "add funds". Send USDC on Solana to the
  address it shows, from any wallet or exchange (no SOL needed).

## Install and set it up

This plugin is in no Hermes plugin list yet. The wallet carries it and installs it for you:

1. In a terminal, run `shinjuku setup --add-to hermes` (`shinjuku.cmd setup --add-to hermes` on Windows). It looks
   for the Hermes app from the Microsoft Store and for the `hermes` command; open the Hermes app once first.
2. Setup asks "Use private AI as Hermes's main model, in a Hermes profile of its own named "shinjuku"?". Answer `y`.
3. Choose the model by its number or its name. The list comes live from the private AI service: it shows the private
   models that are ready now. To switch later: in the Hermes desktop app, choose another model under "Shinjuku private
   AI" in the model picker (the arrow in the chat box) (it shows the new model after your next message; the app has no `/model`); in
   Hermes in a terminal, `/model`.

Only the models under "Shinjuku private AI" in the model picker (the arrow in the chat box) are private. Hermes lists the AI companies that this
computer is signed in to (a ChatGPT sign-in, for example) in every profile. The setup hides them in the `shinjuku`
profile. If one shows up there later (for example after an update of Hermes or a new sign-in), choosing it sends your
next message to that company, not privately.

The setup starts the wallet's private AI on this computer and makes a Hermes profile named `shinjuku` for it. It
changes no setting in the profile you ran it in. Start the new profile with `hermes -p shinjuku`. In the Hermes desktop
app, choose the profile `shinjuku`.

The setup copies this plugin into that profile and keeps the wallet's local key in that profile's own key store.
It also copies the same plugin files into the main Hermes home (`plugins/model-providers/shinjuku-ai/`, with no key
and no setting), because the desktop app can start the `shinjuku` window's chat in the main home before it knows the
profile, and without the plugin there it shows "Unknown provider 'shinjuku'".
When your profile has the wallet's tools, the setup copies them too. If you use the wallet's own Hermes plugin
instead, install it in the new profile as well: `hermes -p shinjuku plugins install shinjuku`. If a profile named
`shinjuku` already exists and Shinjuku did not make it, the setup stops and changes nothing. To change the model
later, run `hermes -p shinjuku model`.

After you restart the computer, your first message in the `shinjuku` profile starts the wallet's private AI again
by itself (it can take a minute). If you stopped it yourself (`shinjuku infer stop`), it stays stopped until you run
`shinjuku infer start` (`shinjuku.cmd infer start` on Windows). The key stays the same.

## What it costs

You pay for each request that Hermes sends to the private AI. One request carries the conversation, the system
prompt and the tool list. A first request is about 47 KB. Its price follows the model you chose: the private AI service
lists each model's price live.

In Hermes each message costs more than the short question that the wallet's setup quotes, because Hermes sends its
own instructions and tools with it; the model list gives today's prices for a short question, and `/shinjuku-payments`
in Hermes shows what each answer cost. Each message is priced by its own length, so the price changes
from one message to the next; a long chat costs more, because Hermes sends the chat so far with each message.

- Each tool step of a task is one more request.
- A tool search step is one more request too. In the Hermes desktop app, many tools sit behind Hermes's tool search,
  so the first use of one of them costs a search request first.
- In USDC, the rates are 15% below the AI service Lyber's listed rates (rounded up). Shinjuku's fee is added after the
  discount; the model list shows it (it is 0 at the time of writing).
- A USDC answer is paid from your AI credit (beta) when it can. The AI credit is USDC that Shinjuku's server holds for
  you, apart from your private balance: a small amount of your private balance moves into it. When the AI service
  reports what an answer used, the credit pays that plus Shinjuku's fee, up to the answer's quoted price, and the rest
  stays as credit for your next answers. When the outcome of an answer is not known, the full quoted price is charged,
  also when no answer arrives. To move unused AI credit back into your private balance, run `shinjuku ai refund`
  (`shinjuku.cmd ai refund` on Windows). A refund can stay pending for a while, and you cannot spend that amount while
  it is pending; a refund that fails comes back as AI credit you can spend. An answer paid in SHINJUKU does not use the
  AI credit.
- An answer the credit cannot pay is paid on its own, at its quoted price: the highest price that the answer can cost
  (its size, plus a full answer of about 1,500 words). The AI service often uses less; for such an answer the unused
  part is not given back. A model that thinks first (Kimi, HY4) spends part of that answer limit on its thinking.
- When an answer is cut off at its limit, Hermes asks again with a longer limit: about 3,100 words, then about 6,100
  words (the plugin stops the limit there). Each new try is one more request, paid at its own price; a try at the same
  limit with the same request does not pay again, and gets the earlier answer while it is still kept. A longer answer
  limit raises the highest price of a try (for example, when this was written, the answer part of the longest try was
  about 0.0081 USDC on DeepSeek and about 0.12 USDC on Kimi). A longer answer stays cut.
- The plugin sets no limit of its own: the wallet pays each request from your AI credit or your private balance, and
  only your own limits from the wallet setup (if you set any) stop a payment.

## Where the money goes

- The wallet pays Shinjuku's AI address privately: no transaction names your wallet as the payer.
- Shinjuku's server asks the AI service Lyber for the answer and pays Lyber for the tokens that the answer used.
  When the AI credit pays, you are charged for what the answer used plus Shinjuku's fee (the full quoted price when
  the outcome is not known). When an answer is paid on its own and uses less than its quoted price, Shinjuku keeps the
  rest.
- Shinjuku's fee for an AI answer is shown in the model list; it is 0 at the time of writing.
- The blockchain network fee of the private payment is paid by Shinjuku.

## What stays private, and what does not

- No transaction names your wallet as the payer.
- No AI account of yours sees the chat. Hermes sends it only to the wallet on this computer, and the wallet sends it
  over Tor. If you chose no Tor in the wallet's setup, the wallet sends it on the normal web, and Shinjuku's server
  sees your IP address (it keeps no log of it). To hide it, turn Tor on: press [o] on the shinjuku home screen.
- Shinjuku's server and the AI service Lyber read each question while they answer it. Depending on the model, a
  processor that Lyber uses can read it too. This is not end-to-end encryption.
- In the `shinjuku` profile, Hermes's helper tasks (titles, summaries, approvals and the others) use the same private
  model, with no fallback service, no external memory and no cloud speech (see the next section).
- Hermes's web search is off in the profile shinjuku, because it would show your IP address to the search sites. Use
  your main Hermes profile for web search. The plugin also writes one line into that profile's `SOUL.md` that tells the
  model so; then the model can answer a search request in plain words without first paying for a step that looks for a
  search tool (the answer itself is paid as usual). The same line tells it never to advise an outside page reader or
  search service there (`web.extract_backend` other than `ddgs`, which reads no page) or turning web tools on: that would
  send the links you type to an outside service without Tor; the wallet's tools open the links you give. A second line there tells the model not to use the terminal or another
  tool to reach the internet (also no web address in the app's preview pane), and not to wait (sleep) for a wallet
  result (a network command there does not use the wallet's Tor, and each step is paid); for money it uses the wallet's
  tools. A third line tells it to call the wallet's balance and receipts tools by name at once, without a paid look-up
  step first. On Windows the plugin turns off Hermes's terminal status reports in
  that profile (`display.program_status`), which showed as raw text there.
- A tool that you turn on yourself (a browser, another plugin) sends its own data to its own service.
- Hermes keeps your conversations on this computer (its session history and memory files). Private payment does not
  remove them.

## Settings the setup writes

All of them go into the `shinjuku` profile only. Each one keeps the chat on the private model, also when you are the
only user of the AI service: a setting that sent text to another service would show that service who you are and
what you ask.

| Setting | Value | Why |
|---|---|---|
| `model` | provider `shinjuku`, the model you chose, the wallet's local address | Every chat answer comes from the private model. |
| `auxiliary.<task>` for each of Hermes's 19 helper tasks (titles, summaries, approvals, review, vision, memory search, speech tags, task helpers, mixture of agents) | `provider: main`, empty `model`, `base_url`, `api_key`, `fallback_chain: []` | A helper task reads your chat too. On `auto`, Hermes can send it to another AI service. |
| `auxiliary.title_generation.model_upgrade_enabled` | `false` | A title upgrade can ask a second model. |
| `auxiliary.background_review.enabled` | `false` | An automatic review sends the whole conversation once more, and each send is a paid request. |
| `fallback_providers`, `delegation.fallback_providers` | `[]`; `fallback_model` removed | When the private AI fails, Hermes would go on with a fallback AI service. Now it stops instead. |
| `memory.provider` | `""` | An external memory service receives your turns. Hermes's own memory on this computer stays on. |
| `stt.enabled` | `false` | Speech to text can send your voice to a cloud service. |
| `voice.auto_tts` | `false` | Spoken answers send the answer text to a speech service. |
| `web.keyless_fallback`, `web.keyless_rescue` | `false` | They send search words to other search services when your search service fails. |
| `web.extract_backend` | `ddgs` | The Hermes app turns a link you type into a link reference, and Hermes has a web service (Exa, Firecrawl, Keenable or another) read the page before the AI sees your message. That service sees the link. `ddgs` (DuckDuckGo) can search but cannot read pages, so in this profile Hermes reads no link itself. The wallet's tools open paid links, over Tor when Tor is on. |
| `agent.disabled_toolsets` | adds `tts`, `image_gen`, `video_gen`, `x_search`, `browser`, `browser-use`, `web`, `search`, `desktop_ui`, `delegation`, `cronjob` | These tools send your text to their own services (speech, image and video generation, X search). The browser tools open a page from this computer's IP address, outside the wallet and Tor. Hermes's web search is off too: it would show your IP address to the search sites. Use your main Hermes profile for web search. Sub-agents (`delegation`) and scheduled jobs (`cronjob`) run paid AI steps in the background with no one asking, so the AI cannot start new ones in this profile (a sub-agent or a job that already runs is not stopped by this). The plugin keeps a list of the names it added (`shinjuku_ai_toolsets.json` in the profile folder): a name that a later version no longer turns off is turned on again at the next start, and a name you turned off yourself stays off. |
| `tools.tool_search.enabled` | `on` | The AI service takes at most 32 tools in one request. Tool search keeps a desktop request at 15 tools. |
| `model_catalog.excluded_providers` | every other provider Hermes knows at setup (your own entries stay) | Hermes lists the AI companies this computer is signed in to in every profile. This hides them, so the model box shows only "Shinjuku private AI". A provider that a later Hermes adds is not in the list. |
| `mcp_servers.shinjuku.tools.exclude` | adds `inference_chat`, `inference_models`, `inference_server` | The main model is already the private AI. These wallet tools would pay a second model for the same chat. |
| `shinjuku_ai.profile` | `true` | It marks the profile as made by Shinjuku. The setup never changes a `shinjuku` profile without it. |
| `shinjuku_ai.payCoin` | `shinjuku` or `usdc`, only after the setup asked | Your answer to "Pay your private AI in SHINJUKU? Each answer costs 25% below the AI service's own price (15% in USDC), plus Shinjuku's fee." (the percents are the ones your wallet reports from Shinjuku's server). The setup asks it only when your wallet holds SHINJUKU and its private AI can take it. With `shinjuku`, each answer is paid from your SHINJUKU balance while your wallet says it can pay in SHINJUKU; when it no longer says so, Hermes tells you once in that chat, with nothing paid, that answers are paid in USDC now. When that balance is too low for an answer, nothing is paid and Hermes tells you so; then `/retry` pays that turn in USDC, its tool steps too, and your next message goes back to SHINJUKU. When Hermes cannot read this setting and your wallet offers SHINJUKU, the wallet starts no new payment and Hermes tells you so; a payment already made can still finish or give its earlier answer. When your wallet has no SHINJUKU, or does not offer it at that time, that answer is paid in USDC. |

The setup changes nothing in your other profiles. Hermes itself adds `gateway: multiplex_profiles: true` to your main
profile's `config.yaml` the first time you chat in the `shinjuku` profile. That is Hermes's own setting for serving
more than one profile, not a setting of this plugin.

## When something goes wrong

- "The private AI did not start": the line after it says why. When your wallet's Tor did not start, choose Shinjuku again
  in `hermes model`; if it fails again, run `shinjuku setup` (`shinjuku.cmd setup` on Windows) and answer
  yes to "Use Tor?". Your wallet and its money stay as they are.
- "The private AI of your Shinjuku wallet is not running on this computer and did not start" (in the chat): you
  stopped it (`shinjuku infer stop`), or a start after a restart did not work. Nothing was sent or paid. Run
  `shinjuku infer start` (`shinjuku.cmd infer start` on Windows), then send your message again.
- An answer goes on and on, with paid steps you did not ask for: press "Stop AI steps" in the Shinjuku panel of the
  Hermes app. To find it:
  1. Open Hermes's right sidebar: click the right sidebar button at the top right (or press Ctrl+J, Cmd+J on a Mac, in
     Hermes's default view).
  2. If the sidebar shows a FILES tab in front (it does after your first message), click the SHINJUKU tab next to it.
  3. Press "Stop AI steps". The button shows while an answer of the private AI runs, and for two minutes after its last
     paid step. The step running at that moment
  still finishes and is paid (its price shows in the panel); every later step is not sent and not paid, and the chat shows
  "Shinjuku: Stopped. No new AI step is paid." Type a new message to go on (in Hermes's terminal chat, or in another profile: type
  /shinjuku-ask with nothing after it first; it asks nothing and pays nothing). In this profile Hermes also starts no paid step by itself after a
  background task ends. When you quit the Hermes app while an answer runs, Hermes first says that the agent keeps
  running; this plugin stops its next paid step (a step already running finishes and is paid). (Stopped steps are refused also when Hermes
  reaches the wallet without this plugin.) The Stop works only with a wallet that refuses AI steps by itself while
  it holds (its AI address and its AI tools); this plugin ships with such a wallet, never alone.
- When Hermes sends the same request again because the answer did not arrive, the wallet does not pay again: it keeps
  the first payment. A try with a longer answer limit after a cut answer is a new request, paid at its own price.
- `/retry` after a full answer asks the model again and pays once for the new answer. `/retry` after an answer that
  did not arrive finishes the first payment and pays nothing new.
- After `shinjuku infer stop` and `shinjuku infer start` (`shinjuku.cmd infer stop` and `shinjuku.cmd infer start`
  on Windows), or a restart of the computer, a question that was paid but whose answer did not arrive is not paid
  again. When the AI credit paid it, the answer comes back while Shinjuku's server still keeps it. When the server no
  longer has it, the wallet says the question was already paid; `/retry` can show those same words again without a new
  payment, so send a different message to get a new paid answer. When it was paid on its own, Hermes shows "This
  question was paid once", and `/retry` asks again and pays once more for a new answer.

## What the plugin does on your computer

So you know before you install:

- **Programs it starts:** at setup, when you run `hermes model`, and at the first message after a restart of the
  computer (not after you ran `shinjuku infer stop`, `shinjuku.cmd infer stop` on Windows), the plugin runs
  `shinjuku infer start` (`shinjuku.cmd infer start` on Windows) with the same program,
  version and wallet folder as the wallet's entry in Hermes's settings (without that entry: the `shinjuku` command
  you installed). This starts the wallet's private AI in the background, on this computer only
  (127.0.0.1:11402). It keeps running after Hermes closes, until you run `shinjuku infer stop` (`shinjuku.cmd infer stop` on
  Windows) or restart the computer. With Tor on, the wallet runs its own Tor in the background, from the Tor files in
  its npm package, each checked by its pinned checksum.
- **Network:** the plugin itself downloads nothing and connects only to the wallet's local address. For the private AI,
  the wallet connects to Shinjuku's server over Tor only, or, when you chose no Tor in the wallet's setup, to
  pay.shinjukustaition.com on the normal web.
- **Money:** each request that Hermes sends in the `shinjuku` profile is paid from your AI credit or your private
  balance, as "What it costs" says. Hermes does not ask before each request: choosing this model is your yes. The wallet's limits
  bound each request and the total.
- **Files:** the plugin makes the Hermes profile `shinjuku`, copies its own files into it, writes that profile's
  `config.yaml` (the table above), keeps the last private model list in that profile's `shinjuku_ai_models.json` (so
  the model box lists the private models also before the wallet answers, and Hermes accepts a switch to one of them in a
  chat that already has a model) and stores the wallet's local key in that profile's own key store through Hermes.
  It reads your current profile's settings to copy the wallet's tools. It changes no setting of another profile: the main Hermes home gets only the plugin's files.
- **Registered twice, through Hermes's public API only:** the plugin registers the `shinjuku` model with Hermes's
  `register_provider` as Hermes loads it (for this Hermes profile), and once more for the whole Hermes process. When
  two Hermes threads load the plugin at the same time (for example after a restart of the computer), Hermes can drop
  the first record, and without the second one the `shinjuku` model would be gone until Hermes restarts ("Unknown
  provider 'shinjuku'"). The second record is offered in the model lists only of a Hermes profile that holds this
  plugin, and in a Hermes profile without the plugin it sends nothing and uses no key. The plugin changes none of
  Hermes's own code.
- **No telemetry:** the plugin sends no usage reports. It has no updater and no Python packages of its own.
- **The wallet is a separate program:** the npm package `shinjuku`, which you install yourself. It is not part of
  this repository.

## Files

- `plugin.yaml`: the plugin's name, version and the Hermes version it needs.
- `__init__.py`: the model provider, its setup and the request rules.
- `README.md`: this file.

The `LICENSE` at the top of this repository covers these files.
