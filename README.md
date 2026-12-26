# Tipsy Hub (Windows + Opera GX)

1. Download `TipsyHub.exe` from Releases into a folder you can write to.
2. Press **Open browser** and log in. Press **Learn tags**.
3. Press **Add**, then **Create pending**.

Data (characters, learned steps, login profile) starts in `%APPDATA%\TipsyHub` and is never uploaded. **Data folder** moves it.
The folder holds your login, so do not choose a shared or public one.
The hub checks this repository's releases at start; the repository must be public for that.
To publish an update, commit and push a new tag such as `v2.0.1`.

Not affiliated with Tipsy. Follow its terms of service and keep batches small.

**AI create / enhance** (in Add) sends the draft text to Anthropic using your own API key,
which is billed to you. The key is stored as plain text in `%APPDATA%\TipsyHub\api_key.txt`.

**Generate image** uses OpenAI with your own API key (billed to you), stored in `openai_key.txt`.
