# Shinjuku private AI for Hermes Agent

Private AI models in Hermes, paid per answer in USDC from a prepaid balance: no account, no email and no card. USDC is a digital dollar: 1 USDC is worth about 1 US dollar.

This plugin is a model provider, like other provider plugins in Hermes's list. It installs and starts no program and downloads no code; it reads data only: the model list, the price list and your balance from Shinjuku's server, or, with a wallet key from version 1.x, the model list from that wallet on this computer. It saves nothing itself: it asks Hermes's own functions to save your key (in the `.env` file of your Hermes profile) and the model you choose (in Hermes's settings).

## Install

1. Get a key at https://shinjukustaition.com/ai-key: tap **Make my key**. The page makes the key in your browser; making it sends nothing. You copy the key in the page's step 3 (**Connect Hermes**), after your USDC is on it. A recovery code is optional: it brings back your key and your USDC if you lose the key, or if the page closes before your USDC arrives. Shinjuku's server stores only a fingerprint of the key (its SHA-256), never the key itself; the key goes to the server with each request, where it is checked against that fingerprint.
2. Add USDC to the key on the same page. The page gives you a new one-time address on the Solana network for each top-up. Send exactly the amount it shows, on Solana, within the time it shows: on another network the money does not arrive, and another amount, or the amount in two payments, may wait for a manual check. The page then adds the USDC to your key. If the page closes first, open it again in the same browser, or with your recovery code: the USDC is added then. In a private window with no recovery code, keep the page open until your USDC arrives.
3. Install the plugin. In a terminal:

   ```bash
   hermes plugins install shinjuku-ai
   ```

   In Hermes Cloud: open your agent, then **Hermes Market**, find the **shinjuku-ai** card and tap **Install**. Both install the copy that Hermes's catalog reviewed, which can be an older version than this one until the catalog lists this version. This version before that: `hermes plugins install ShinjukuStaition/hermes-shinjuku-ai`, or in Hermes Market > **+** paste `https://github.com/ShinjukuStaition/hermes-shinjuku-ai` in **Repository**, tap **Review repository**, then **Install** (Hermes marks this address **Unverified**). A copy from the GitHub address does not move to the catalog's copy by itself: uninstall it (Hermes Market > **Installed** > **Uninstall**, or `hermes plugins uninstall shinjuku-ai`), then install it again as above.
4. Paste your key when Hermes asks for `SHINJUKU_API_KEY` (in Hermes Cloud: **Settings** > **Providers & Keys** > **Add key**, in the Shinjuku row): the key (it starts with `sk-shinjuku-`), not a recovery code from the key page (it starts with `CODE1-`). If `SHINJUKU_API_KEY` holds a recovery code, the plugin stops each question and says so, and `hermes model` does not save one.
5. Type `hermes model` (or open the model list in the app) and choose **Shinjuku private AI**. In a terminal, Shinjuku's step asks about your key (Enter keeps it; R pastes a new one, which stays hidden), then lists the models, each with its plain name and, for a key from the key page, an estimated price for a plain question when Shinjuku's price list has that model (for example `deepseek-v4.1-flash-… · DeepSeek V4.1 Flash · about 0.0032 USDC a plain question`). The estimate assumes about 12,000 tokens sent (Hermes's tool list) and 300 in the answer, and includes Shinjuku's fee per answer from the price list (`fee_atomic`, 0 USDC today); a question that uses tools costs more. If the price list does not load, the list shows names only; a wallet key from version 1.x gets names only. If your Hermes version has no model list for plugins, the step says so in one line; then paste your key with `hermes setup`.

After an update, close and open Hermes again if you still see the old words.

**Coming from version 1.x?** Your setup keeps working. Version 1.x saved the address of your Shinjuku wallet on this computer (`http://127.0.0.1:11402/chat/v1`) in Hermes's settings. With that address and your wallet's key, Hermes keeps sending to your wallet, and your wallet pays as before. To move to a key from the page above: run `hermes model`, choose **Shinjuku private AI**, press `R` and paste the new key: the step saves Shinjuku's address itself. Your wallet and its money stay as they are.

## Use

Ask as usual. To see your balance, type `/usage`. When the balance is too low for a question, Hermes says so and nothing is charged; add USDC on the key page.

If someone else saw your key, use **Move to a new key** on the key page: it moves the whole balance to a new key, and the old key stops working. Shinjuku's server sees that move and keeps a record that the old key moved to the new one.

If Shinjuku's server does not answer at all, Hermes shows no message and does not stop by itself (in a test with Hermes 1.0.8 it still waited after 30 minutes). Press Ctrl+C to stop, then ask again later. Nothing is charged for a question that did not reach the server.

## Price

Each answer costs what the AI service Lyber charges for it, less 25%. Shinjuku adds a fee per answer, which is 0 USDC today. Before a question runs, its most possible cost (the whole answer length) is held from your balance; after the answer, only what it used is taken and the rest is free again. If the answer is lost on the way (a timeout), the hold stays until Shinjuku's server can read what the AI service did, then only that is taken. The price list, with each model's rates and the fee in force (`fee_atomic`), is at https://pay.shinjukustaition.com/api/x402/ai/v1/models.

## What is sent and who sees it

- **Your requests and your key.** Hermes sends your prompts, tool definitions, tool results and `SHINJUKU_API_KEY` to Shinjuku's server at `https://pay.shinjukustaition.com`. That host is not behind Cloudflare.
- **The AI service.** Shinjuku's server sends each request, without your key, to the AI service Lyber, which answers it. Shinjuku's server and Lyber read each question while they answer it; this is not end-to-end encryption. Shinjuku's server writes no question and no answer to disk. It keeps an answer in memory for up to 10 minutes, so that a request Hermes sends again after a lost connection gets the same answer and is not charged twice.
- **Your key links your questions.** Every question with one key is paid from one balance, so Shinjuku's server can tell that those questions come from the same key. **Move to a new key** does not hide that link: Shinjuku's server keeps a record that the old key moved to the new key.
- **A wallet key from version 1.x.** A key of a Shinjuku wallet on this computer (48 letters and digits) goes to the wallet's address on this computer (`127.0.0.1`), as in version 1.x; the wallet pays from its own balance. If Hermes's settings lose that address (for example after you choose another provider and then Shinjuku again), Hermes sends that key to Shinjuku's server, which refuses it and charges nothing. To go back to your wallet, run `hermes model`, choose **Shinjuku private AI**, and press Enter at the key question: a wallet key gets your wallet's address again.
- **Your IP address.** Shinjuku's server sees the IP address that each request comes from: your computer's, or, when Hermes runs in Hermes Cloud, the address of that Hermes Cloud server. It keeps no log of it. A way to use this provider over Tor is not offered yet.
- **Your top-up.** A top-up from a normal wallet shows on the Solana network as a payment to a Shinjuku address. For it, Shinjuku signs notes without seeing which key they are for, and the key page then adds the notes to your key: Shinjuku keeps no record that links the payment to the key. With few users the amount and the time can still match; a common amount, and adding it in parts (a choice on the key page), make that harder.
- **Your balance.** Shinjuku holds your prepaid balance. It is not in a wallet of your own. Your USDC becomes your AI balance: it stays on your key, does not expire, and cannot be taken out. Add only what you plan to use.
- **The model list.** Hermes reads the model list from Shinjuku's server with your key, and so does Shinjuku's step in `hermes model` (with a wallet key from version 1.x, it reads that wallet's list on this computer). The plugin also reads it without your key, to pick a model for Hermes's side tasks (chat titles), and keeps it in memory only. In a terminal, `hermes model` also reads Shinjuku's public price list (`https://pay.shinjukustaition.com/api/x402/ai/v1/models`, without your key) to show each model's price.
- **Your key on this computer.** Hermes keeps `SHINJUKU_API_KEY` in its own settings file (`.env` of your Hermes profile). A key you paste in `hermes model` is saved there by Hermes's own save, and the model you choose is saved in Hermes's `config.yaml` by Hermes's own save. The plugin keeps no other copy. It reads a saved key only through Hermes; in `hermes model` it asks you for a new key in the terminal, has Hermes save it, and then reads it back through Hermes.
- **A recovery code in place of the key.** If `SHINJUKU_API_KEY` holds a recovery code from the key page, Hermes's own model-list reads still send it to Shinjuku's server before this plugin can stop anything; the plugin then stops each question. Shinjuku's server refuses a recovery code and keeps no copy of it. Make a new code then: on the key page, open the old code and use **Move to a new key**; the page makes a new code and moves your balance to its key.
- **With nobody at the terminal.** Shinjuku's step in `hermes model` asks for your key only in a terminal. Without one it asks nothing, changes nothing and says so. Hermes runs that step only in `hermes model`, never in a chat, a scheduled job or the messaging gateway.
- **Other Hermes features** do not go through this provider: web search, page reads, browser tools and terminal commands go to their own services, which see your words or links and your IP address.
- **No telemetry.** The plugin has no telemetry and reports no usage. Its own requests (the model list, the price list, the balance) carry Hermes's usual `User-Agent`.

## Uninstall

```bash
hermes plugins uninstall shinjuku-ai
```

Then choose another provider in `hermes model`. Your balance stays on Shinjuku's server under your key; you can use the key again later.

## License

MIT.
