# Helldivers Discord RPC (unofficial)

A small Windows app that shows your Helldivers 2 planet, mission, difficulty, squad and
time left as your Discord status. It reads the text on your screen to do that.

This is a fan project. Arrowhead Game Studios did not make or approve it. The code was
written with Claude (AI), and the planet pictures and icons are AI-made.

## What it does on your computer

- Takes pictures of the game window while that window is in front, and reads the text in
  them. The pictures stay in memory and are never saved or uploaded.
- Sends the status to the Discord app on the same computer through Discord's own local pipe.
- Listens for two shortcut keys (Ctrl+F8 and Ctrl+F9 unless you change them).
- Looks at the clipboard only after you press "Get my own" in the settings, to pick up the
  Discord application ID you copy.
- Opens your browser only for that same button.
- Keeps its settings, a log and the text of the screens after a mission in its own folder.

It does not open the game's process, read its memory, change its files or load anything into
it. It makes no internet connections of its own, needs no admin rights and does not start
with Windows.

## What is in here

| Folder | What |
| --- | --- |
| `app` | The whole app, in Python. Start reading at `hd2_status.py`. |
| `lists` | Names of planets and missions, and the status lines. |
| `models` | The two text reading models (PaddleOCR). |
| `pictures` | Planet pictures and icons. |
| `exe` | C source of the two small starter programs. |
| `installer` | NSIS script of the single exe version. |
| `build.sh` | Builds everything. |

## Building it

On Linux, or on Windows inside WSL:

```
sudo apt install python3-pip unzip zip gcc-mingw-w64-x86-64 nsis
curl -LsSf https://astral.sh/uv/install.sh | sh
./build.sh
```

The zip and the single exe end up in `out`. The script takes Python 3.13.14 for Windows from
python-build-standalone and the packages in `requirements.txt` from PyPI, leaves out the parts
the app does not use, compiles the two starters and adds the app.

A build gives the same files as version 1.7, except for:

- the build time inside the two starters (4 bytes each),
- `INSTALLER`, `REQUESTED` and `RECORD`, small notes that Python's installer leaves behind.

## Running it from source

On Windows with Python 3.13:

```
pip install numpy==2.6.0 onnxruntime==1.30.0 pillow==13.0.0 mss==10.2.0 rapidfuzz==4.0.1
python app\hd2_status.py
```

## Credits

See `CREDITS.md`.
