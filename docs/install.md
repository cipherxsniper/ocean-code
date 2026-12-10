# Install

## One line, any shell (recommended)

=== "macOS / Linux / Termux"

    ```sh
    curl -fsSL https://aioceanblue.com/install | sh
    ```

=== "Windows (PowerShell)"

    ```powershell
    irm https://aioceanblue.com/install.ps1 | iex
    ```

Both of those are short redirects to the canonical installer on Hugging Face
(`huggingface.co/cipherxsnier/ocean-code`) — the short URL exists specifically
because the long one is easy to mistype or have mangled by a mobile keyboard
line-wrapping it mid-paste. If you'd rather use the long form directly:

```sh
curl -fsSL https://huggingface.co/cipherxsnier/ocean-code/resolve/main/install.sh | sh
```

!!! warning "Paste it as one unbroken line"
    If your terminal splits a long pasted URL across two lines, it'll run as
    two broken commands instead of one. If that happens, paste into a plain
    text field first to check it reads correctly, then copy from there.

The installer needs only Python 3.9+. It installs to `~/ocean-code` and adds
a launcher at `~/.local/bin/ocean`. It will print a line to add that
directory to your `PATH` if it isn't already there.

## From source (this repo)

```sh
git clone https://github.com/cipherxsniper/ocean-code
cd ocean-code
python3 ocean_code.py
```

## First run

```sh
ocean init
```

Detects your OS and GPU, picks a sensible default brain (`free` / `fast` /
`max`), and saves it. Safe to re-run any time; never required before first
launch, just recommended.
