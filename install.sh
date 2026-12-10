#!/bin/sh
# Ocean Code CLI — one-command installer (Linux / macOS / WSL / Termux).
#   curl -fsSL https://huggingface.co/cipherxsnier/ocean-code/resolve/main/install.sh | sh
# Pure-Python (stdlib only) — no pip packages needed.
set -e
REPO="cipherxsnier/ocean-code"
DIR="$HOME/ocean-code"
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
  echo "  Python 3 not found. Install it (e.g. 'sudo apt install python3' or 'pkg install python') then re-run."
  exit 1
fi
echo "  Ocean Code CLI installer  ($("$PY" --version 2>&1))"
mkdir -p "$DIR"
# list every file in the repo, download each from Hugging Face
FILES=$("$PY" - "$REPO" <<'PY'
import json,sys,urllib.request
repo=sys.argv[1]
d=json.load(urllib.request.urlopen("https://huggingface.co/api/models/"+repo))
print("\n".join(s["rfilename"] for s in d["siblings"]))
PY
)
for f in $FILES; do
  mkdir -p "$DIR/$(dirname "$f")"
  curl -fsSL "https://huggingface.co/$REPO/resolve/main/$f" -o "$DIR/$f"
done
# launcher on PATH
cat > "$DIR/ocean" <<EOF
#!/bin/sh
PYTHONIOENCODING=utf-8 exec "$PY" "$DIR/ocean_code.py" "\$@"
EOF
chmod +x "$DIR/ocean"
# pull in your open-licensed Claude Code skills (RunPod toolset, etc.) if present
"$PY" "$DIR/ocean_code.py" --import-claude 2>/dev/null || true
BIN="$HOME/.local/bin"; mkdir -p "$BIN"; ln -sf "$DIR/ocean" "$BIN/ocean"
echo "  Installed to $DIR"
case ":$PATH:" in *":$BIN:"*) : ;; *) echo "  Add to PATH:  export PATH=\"\$HOME/.local/bin:\$PATH\"" ;; esac
echo "  Run:  ocean      (unlock the fast model with:  /router nvidia nvapi-YOURKEY )"
