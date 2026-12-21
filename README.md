# Shinjuku private AI for Hermes Agent

![Shinjuku: private AI models in Hermes](docs/hermes-ai-card.png)

Private AI models in Hermes, paid per answer in USDC from a prepaid balance: no account, no email and no card. USDC is a digital dollar: 1 USDC is worth about 1 US dollar.

This plugin is a model provider, like other provider plugins in Hermes's list. It installs, downloads and starts nothing, and it reads or writes no file. Hermes asks you for your key and keeps it.

## Install

1. Get a key at https://shinjukustaition.com/ai-key. The page makes the key in your browser and shows it once: copy it. Shinjuku's server gets only a fingerprint of it (its SHA-256), never the key itself.
2. Add USDC to the key on the same page. The page gives you a new one-time address on the Solana network for each top-up. Send exactly the amount it shows, on Solana: on another network the money does not arrive. Your balance goes up about a minute after the network confirms the payment.
3. Install the plugin:

   ```bash
   hermes plugins install shinjuku-ai
   ```

   In the Hermes app: open **Hermes Market**, search for `shinjuku`, and install **shinjuku-ai**.
4. Paste your key when Hermes asks for `SHINJUKU_API_KEY`.
5. Type `hermes model` (or open the model list in the app) and choose **Shinjuku private AI**, then a model.

**Coming from version 1.x?** Version 1.x used a Shinjuku wallet on your computer and saved its local address (`127.0.0.1`) in Hermes's settings. Run `hermes model` and choose **Shinjuku private AI** again, so Hermes uses the new address. Your old key does not work here: get a new key at the page above. Your wallet and its money stay as they are.

## Use

Ask as usual. To see your balance, type `/usage`. When the balance is too low for a question, Hermes says so and nothing is charged; add USDC on the key page.

To start a new history, use **New key** on the key page: it moves the whole balance to a new key, and the old key stops working. Shinjuku's server sees that move.

If Shinjuku's server does not answer at all, Hermes shows no message and does not stop by itself (in a test with Hermes 1.0.8 it still waited after 30 minutes). Press Ctrl+C to stop, then ask again later. Nothing is charged for a question that did not reach the server.

## Price

Each answer costs what the AI service Lyber charges for it, less 20%. Shinjuku adds a fee per answer, which is 0 USDC today; the model list on Shinjuku's server names the fee in force (`fee_atomic`). Before a question runs, its most possible cost (the whole answer length) is held from your balance; after the answer, only what it used is taken and the rest is free again. If the answer is lost on the way (a timeout), the hold stays until Shinjuku's server can read what the AI service did, then only that is taken. `GET /models` on Shinjuku's server lists each model's rates.

## What is sent and who sees it

- **Your requests and your key.** Hermes sends your prompts, tool definitions, tool results and `SHINJUKU_API_KEY` to Shinjuku's server at `https://pay.shinjukustaition.com`. That host is not behind Cloudflare.
- **The AI service.** Shinjuku's server sends each request, without your key, to the AI service Lyber, which answers it. Shinjuku's server and Lyber read each question while they answer it; this is not end-to-end encryption. Shinjuku's server keeps no question and no answer.
- **Your key links your questions.** Every question with one key is paid from one balance, so Shinjuku's server can tell that those questions come from the same key. **New key** starts a new, unlinked history from then on.
- **Your IP address.** Shinjuku's server sees the IP address of your computer. It keeps no log of it. A way to use this provider over Tor is not offered yet.
- **Your top-up.** A top-up from a normal wallet shows on the Solana network as a payment to a Shinjuku address. Shinjuku's server deletes the link between that address and your key after the deposit is credited and the address is closed.
- **Your balance.** Shinjuku holds your prepaid balance. It is not in a wallet of your own. An unused balance is not paid back yet: add only what you plan to use.
- **The model list.** The plugin reads the model list from Shinjuku's server with your key and keeps it in memory only.
- **Other Hermes features** do not go through this provider: web search, page reads, browser tools and terminal commands go to their own services, which see your words or links and your IP address.
- **No telemetry.** The plugin sends nothing else and reports no usage.

## Uninstall

```bash
hermes plugins uninstall shinjuku-ai
```

Then choose another provider in `hermes model`. Your key and its balance stay on Shinjuku's server; you can use the key again later.

## License

MIT.
