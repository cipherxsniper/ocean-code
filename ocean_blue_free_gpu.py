"""Ocean Blue on a FREE GPU (Google Colab or Kaggle Tesla T4) — the brain behind Ocean Code, for $0.

WHY: RunPod ran out of credit, so the paid endpoints time out. A free T4 (15 GB) runs Blue-5 (7B) comfortably and
serves it OpenAI-compatible, so Ocean Code works with no GPU bill. (Blue-20 is 32.8B and will NOT fit a T4 — this
serves Blue-5; use RunPod for Blue-20.)

HOW TO USE  (takes ~3-5 min the first time while the model downloads):
  COLAB:  Runtime -> Change runtime type -> T4 GPU.  Paste this whole file into one cell and run it.
  KAGGLE: Notebook -> Settings -> Accelerator -> GPU T4 x2 (one is used).  Paste and run.
  It prints:   OCEAN CODE  ->  /gpu https://xxxxx.trycloudflare.com
  Copy that line's URL. In Ocean Code type:   /gpu https://xxxxx.trycloudflare.com
  Ocean Code now runs on this free GPU. Keep the notebook tab open; closing it or the ~90-min idle limit ends it.

LIMITS (the honest part): Colab free idles out after ~90 min and caps a session ~12 h; Kaggle gives ~30 h/week,
~9 h a session. This is not a 24/7/365 server — it is a free GPU for while you are working. Start it when you sit down.

OPTIONAL auto-register: set OCEAN_LICENSE_KEY below to your ocx_ owner key and this also tells the gateway the URL, so
Ocean Code (and your customers on Ocean Code Cloud) pick it up automatically without pasting. Leave blank to skip.
"""
import subprocess
import sys
import time

MODEL_REPO = "cipherxsnier/ocean-blue-blue5"      # Blue-5, 7B — fits a free T4
SERVED_NAME = "ocean-blue"
PORT = 8000
OCEAN_LICENSE_KEY = ""                              # optional: your ocx_ key, to auto-register with the gateway
GATEWAY = "https://aioceanblue.com/api/oc/v1/register-gpu"


def sh(cmd, **kw):
    return subprocess.run(cmd, shell=True, **kw)


def main():
    print("≋ OCEAN BLUE // FREE GPU NODE — setting up (first run downloads the model, a few minutes)\n")
    # 1) a GPU must be attached
    if sh("nvidia-smi -L", capture_output=True).returncode != 0:
        sys.exit("No GPU attached. Colab: Runtime -> Change runtime type -> T4 GPU. Kaggle: Settings -> Accelerator -> GPU.")
    sh("nvidia-smi --query-gpu=name,memory.total --format=csv,noheader")
    # 2) vLLM serves an OpenAI-compatible API; cloudflared makes a public https URL with no account
    print("\ninstalling vLLM + cloudflared (quiet)…")
    sh("pip install -q 'vllm==0.6.3' >/tmp/pip.log 2>&1")
    sh("wget -q -O /usr/local/bin/cloudflared "
       "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 && "
       "chmod +x /usr/local/bin/cloudflared")
    # 3) start the model server (7B fits a T4 in fp16 with room; cap context to 4096 like Blue-5)
    print("starting Ocean Blue (Blue-5) on the T4…")
    srv = subprocess.Popen(
        [sys.executable, "-m", "vllm.entrypoints.openai.api_server", "--model", MODEL_REPO,
         "--served-model-name", SERVED_NAME, "--port", str(PORT), "--max-model-len", "4096",
         "--gpu-memory-utilization", "0.90", "--dtype", "float16", "--disable-log-requests"],
        stdout=open("/tmp/vllm.log", "w"), stderr=subprocess.STDOUT)
    # 4) wait until it answers
    import urllib.request
    for _ in range(120):
        time.sleep(5)
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/v1/models", timeout=4)
            print("✓ model is up")
            break
        except Exception:  # noqa: BLE001
            if srv.poll() is not None:
                sh("tail -40 /tmp/vllm.log")
                sys.exit("the model server exited; see the log above")
    else:
        sys.exit("model did not come up in 10 min; see /tmp/vllm.log")
    # 5) public URL via cloudflared quick tunnel
    tun = subprocess.Popen(["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{PORT}", "--no-autoupdate"],
                           stdout=open("/tmp/cf.log", "w"), stderr=subprocess.STDOUT)
    url = ""
    for _ in range(60):
        time.sleep(2)
        try:
            for ln in open("/tmp/cf.log"):
                if "trycloudflare.com" in ln:
                    import re
                    m = re.search(r"https://[-a-z0-9]+\.trycloudflare\.com", ln)
                    if m:
                        url = m.group(0)
                        break
        except OSError:
            pass
        if url:
            break
    if not url:
        sh("tail -20 /tmp/cf.log")
        sys.exit("could not get a public URL from cloudflared; see the log above")
    # 6) optional: tell the gateway, so Ocean Code + customers auto-use it
    if OCEAN_LICENSE_KEY:
        try:
            import json
            import urllib.request
            req = urllib.request.Request(GATEWAY, data=json.dumps({"url": url + "/v1", "model": SERVED_NAME,
                                         "note": "free T4 Colab/Kaggle"}).encode(),
                                         headers={"Authorization": "Bearer " + OCEAN_LICENSE_KEY, "Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=20)
            print("✓ registered with Ocean Code Cloud — clients will use it automatically")
        except Exception as e:  # noqa: BLE001
            print("(could not auto-register:", str(e)[:120], "— paste the URL manually instead)")
    print("\n" + "=" * 70)
    print("  OCEAN CODE  ->  /gpu " + url)
    print("  (paste that into Ocean Code. Keep THIS tab open while you work.)")
    print("=" * 70 + "\n")
    try:
        srv.wait()
    except KeyboardInterrupt:
        srv.terminate()
        tun.terminate()


if __name__ == "__main__":
    main()
