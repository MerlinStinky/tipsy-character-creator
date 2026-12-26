# Tipsy character creator

Creates characters on tipsy.chat from a JSON file, using your own logged-in browser.

## Use
1. Download the program for your system from Releases. You need Chrome or Edge.
2. Put it in its own folder with `characters.json` (copy `characters.example.json`) and any images.
3. Run it and type `teach`. Log in and create one character by hand, following the prompts.
   Then put that name in `done.json`, e.g. `["Mara"]`.
4. Run it again and type `run`. From a terminal, `run --auto` skips the review pause.

On macOS or Linux, first run `chmod +x` on the file and start it from a terminal.
The programs are unsigned, so Windows or macOS may warn you.

## Run from source
    pip install -r requirements.txt
    python tipsy_characters.py teach

## Notes
- Not affiliated with Tipsy. Follow its terms of service and keep batches small.
- `tipsy_profile/` holds your login session. Never share or commit it.
