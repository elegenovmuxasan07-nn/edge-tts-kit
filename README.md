# edge-tts-kit

Free Uzbek text-to-speech toolkit built on [Edge-TTS](https://pypi.org/project/edge-tts/).
No API key, no account, no subscription. Pure Python, works on a computer or on an
Android phone in Termux. Needs an internet connection (Edge-TTS uses Microsoft's free
online voice service, which is unofficial and can change).

## Files

| File | What it does |
|---|---|
| `make_voiceover.py` | Turns a complete Uzbek script into **one MP3** |
| `check_uz_voices.py` | Checks whether `uz-UZ-MadinaNeural` and `uz-UZ-SardorNeural` exist and really produce audio |
| `generate_uz_samples.py` | Makes short test clips (one MP3 per sentence, per voice) |
| `uz_test_sentences.txt` | Test sentences with oʻ and gʻ |
| `example_script_uz.txt` | A small example script for `make_voiceover.py` |
| `requirements.txt` | Just `edge-tts` |

## Status (please read)

- The voices have **not** been verified by the author: the build environment could not
  reach Microsoft's voice service. Run `check_uz_voices.py` on your own device.
- The scripts' logic (splitting, resuming, joining, pauses, failure handling) was tested
  with a mock voice service. That does not show how the real voices sound.
- Not yet run on a real Android device.
- No script can judge how natural the Uzbek sounds. Always listen to the result.

## Install

Computer:

```bash
pip install -r requirements.txt
```

Android (Termux), step by step:

1. Install **Termux** from F-Droid (https://f-droid.org/packages/com.termux/) or its
   GitHub releases. Avoid old Play Store builds.
2. Put `edge_tts_kit_v2.zip` in your phone's Downloads, then in Termux:

```bash
termux-setup-storage              # tap Allow
pkg update -y && pkg install -y python unzip
mkdir edge-tts-kit
unzip ~/storage/downloads/edge_tts_kit_v2.zip -d edge-tts-kit
cd edge-tts-kit
pip install -r requirements.txt
```

If `pip install` fails while building `aiohttp`, `multidict`, `yarl` or `frozenlist`:

```bash
pkg install -y clang make libffi openssl
AIOHTTP_NO_EXTENSIONS=1 MULTIDICT_NO_EXTENSIONS=1 YARL_NO_EXTENSIONS=1 \
FROZENLIST_NO_EXTENSIONS=1 pip install edge-tts
```

Do not run `pip install --upgrade pip` in Termux (it is blocked). If you get 403 or
connection errors later, update the library: `pip install -U edge-tts`.

## Step 1: check the voices

```bash
python check_uz_voices.py
```

Verdicts: `AVAILABLE` (listed and really produced audio), `NOT_FOUND`,
`LISTED_BUT_SYNTHESIS_FAILED`, or `UNKNOWN` (service unreachable, nothing verified).

## Step 2: make a voiceover from your script

Write your script in a UTF-8 text file (see `example_script_uz.txt`), then:

```bash
python make_voiceover.py myscript.txt --out ~/storage/downloads/voiceover.mp3
```

Open the Files app, go to Downloads, and tap `voiceover.mp3`.

Script rules:

- Blank line = new paragraph. Lines starting with `#` are comments and are not spoken.
- Write numbers as words (`yigirma besh`, not `25`). Digits trigger a warning because
  Edge-TTS can misread them.
- Short sentences sound better.
- Links, emoji and markdown marks (`* _ \``) are removed automatically.
- oʻ and gʻ may be typed with `ʻ`, `'` or `’`; all are accepted.

Useful options:

```bash
python make_voiceover.py myscript.txt --dry-run              # preview chunks, no internet
python make_voiceover.py myscript.txt --voice uz-UZ-SardorNeural
python make_voiceover.py myscript.txt --rate=+8% --pitch=-3Hz   # note the = sign
python make_voiceover.py myscript.txt --apostrophe ascii        # try another oʻ/gʻ spelling
```

`--apostrophe` accepts `modifier` (default, the proper Uzbek letter ʻ), `ascii` or
`right-quote`. If a voice mispronounces oʻ/gʻ, make the same script with another
spelling and compare by ear.

Optional, needs ffmpeg (`pkg install ffmpeg` in Termux):

```bash
python make_voiceover.py myscript.txt --pause-ms 600    # silence after each paragraph
python make_voiceover.py myscript.txt --reencode        # clean single re-encoded file
```

Without ffmpeg the chunks are joined directly, which normal MP3 players handle fine.

If the connection drops, nothing partial is written. Run the same command again:
chunks already finished are reused. If any chunk fails, no MP3 is produced, so you never
get a file with silently missing sentences.

## Step 3 (optional): test clips for comparing voices

```bash
python generate_uz_samples.py --out ~/storage/downloads/uz_samples
python generate_uz_samples.py --apostrophe all     # all three oʻ/gʻ spellings
```

Files are named like `s02_modifier.mp3`. Edit `uz_test_sentences.txt` for your own
sentences. "ALL_CLIPS_CREATED" only means the files exist, not that they sound right.

## Troubleshooting

| Problem | Try |
|---|---|
| `UNKNOWN` / connection errors | Check internet, then `pip install -U edge-tts` |
| Voice not found | Run `check_uz_voices.py`; use only voices it reports |
| Digits read wrongly | Write numbers as words |
| oʻ / gʻ sound wrong | Try `--apostrophe ascii`, compare by ear |
| `--rate -10%` errors | Use an equals sign: `--rate=-10%` |
