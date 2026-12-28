#!/usr/bin/env python3
"""
Prepare the parts of citrello.app that run Citrello's own Python in the browser (Pyodide):

  /check  the paper checker: site/public/check-py/
  /app    the web app: the desktop interface (ui.html) as site/public/app/index.html, and the desktop app's code
          in site/public/app/py/ (webapp.py answers the interface's requests with app.py, inside the browser)
  /engine Pyodide itself, which both need: the site's own copy, so opening Citrello depends on no other service

The paper and the library never leave the visitor's computer. This copies the modules, the bundled citation
styles (and BibTeX styles for arXiv) and the pure-Python wheels, with a manifest each page reads.

  python packaging/build_web_check.py
"""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "site", "public", "check-py")
MODULES = ["doccheck.py", "citeformat.py", "citrello_core.py", "library.py", "latex.py"]
# pure-Python packages (lxml and typing-extensions come from Pyodide itself); pinned for reproducible builds
WHEELS = ["python-docx==1.2.0", "citeproc-py==0.12.1", "pypdf==6.17.0", "pyodide-http==0.2.2"]

APP_OUT = os.path.join(ROOT, "site", "public", "app")
# everything app.py imports, plus the web runtime
APP_MODULES = ["webapp.py", "app.py", "citrello_core.py", "library.py", "citeformat.py", "doccheck.py", "latex.py",
               "arxiv.py", "zotero_local.py", "bridge_client.py", "usage.py", "updater.py", "word_addin.py",
               "codex_config.py", "mcp_server.py", "fulltext.py", "sources.py", "docconvert.py", "supervisor.py", "research_map.py"]
APP_WHEELS = WHEELS + ["pybtex==0.26.1", "latexcodec==3.0.1"]
# from Pyodide's own repository (compiled for the browser)
APP_PYODIDE = ["lxml", "micropip", "typing-extensions", "sqlite3", "ssl", "pyyaml"]

# Pyodide: its version is in the address (site/public/_headers lets browsers keep these files for good), and in worker.js
# and check-worker.js. Each file must have the fingerprint it had when this version was chosen (as in Pyodide's own npm
# package); the packages' fingerprints are in its lock file.
ENGINE_VERSION = "0.27.7"
ENGINE_FROM = f"https://cdn.jsdelivr.net/pyodide/v{ENGINE_VERSION}/full/"
ENGINE_OUT = os.path.join(ROOT, "site", "public", "engine", ENGINE_VERSION)
ENGINE = {
    "pyodide.js": "b4cb23a53aba19c221659b9fb40a2f18281d685691dc06647fb0afd0681baf98",
    "pyodide.asm.js": "6b4c90de5b7172873f04f21884d0e9d2274e305fe32116558fe3e4fbe3618d51",
    "pyodide.asm.wasm": "a50dd1843f805a0b7c45b61037ee0d7b26dfe85efe0e18ef95a34ad24e401f5f",
    "python_stdlib.zip": "16611534726e5d8ac2bd8f926410b2dcb8d6f49aa24913463533b457a2115c16",
    "pyodide-lock.json": "9c45b916001a750f4102fc287494f3eab215909c7535c626a20db80fd6333e2c",
}
ENGINE_NOTICE = f"""Citrello runs in the browser with these files, unchanged copies of other people's open-source work:

Pyodide {ENGINE_VERSION} (Mozilla Public License 2.0), with CPython and its standard library (PSF License)
  source: https://github.com/pyodide/pyodide/tree/{ENGINE_VERSION}
From the same Pyodide release, each under its own licence (in the package, or in the source above):
  lxml (BSD), PyYAML (MIT), micropip (MPL 2.0), packaging (Apache 2.0 or BSD), typing_extensions (PSF),
  SQLite (public domain), OpenSSL 1.1.1w (OpenSSL License: this product includes software developed by the
  OpenSSL Project for use in the OpenSSL Toolkit, https://www.openssl.org/)
"""


def engine_files(lock):
    """The packages the pages load and what those need, from Pyodide's lock file: {file name: fingerprint}."""
    files, todo = {}, list(APP_PYODIDE)
    while todo:
        p = lock["packages"][todo.pop().lower()]
        if p["file_name"] not in files:
            files[p["file_name"]] = p["sha256"]
            todo += p["depends"]
    return files


def _fetch(name, sha):
    """One engine file, unless it's here already. The service it comes from turns a request down now and then."""
    path = os.path.join(ENGINE_OUT, name)
    if os.path.exists(path):
        with open(path, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() == sha:
                return
    for wait in (1, 2, 4, 8, 15, 30, 0):
        try:
            with urllib.request.urlopen(ENGINE_FROM + name, timeout=60) as r:
                data = r.read()
            break
        except OSError as e:
            if not wait:
                raise SystemExit(f"Couldn't download {ENGINE_FROM + name}: {e}")
            time.sleep(wait)
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"{name} isn't the file that was expected (its fingerprint differs)")
    with open(path, "wb") as f:
        f.write(data)


def build_engine():
    os.makedirs(ENGINE_OUT, exist_ok=True)
    for name, sha in ENGINE.items():
        _fetch(name, sha)
    with open(os.path.join(ENGINE_OUT, "pyodide-lock.json"), encoding="utf-8") as f:
        packages = engine_files(json.load(f))
    for name, sha in packages.items():
        _fetch(name, sha)
    with open(os.path.join(ENGINE_OUT, "NOTICE.txt"), "w", encoding="utf-8") as f:
        f.write(ENGINE_NOTICE)
    print(f"Engine ready in {ENGINE_OUT}: {len(ENGINE) + len(packages)} files")


def _version():
    import re
    return re.search(r'^VERSION = "([^"]+)"', open(os.path.join(ROOT, "citrello_core.py"), encoding="utf-8").read(),
                     re.M).group(1)


def build_app():
    out = os.path.join(APP_OUT, "py")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    for m in APP_MODULES:
        shutil.copy2(os.path.join(ROOT, m), out)
    styles = []
    for p in sorted(glob.glob(os.path.join(ROOT, "styles", "**", "*"), recursive=True)):
        rel = os.path.relpath(p, os.path.join(ROOT, "styles")).replace(os.sep, "/")
        if os.path.isfile(p) and not rel.endswith(".md"):
            os.makedirs(os.path.dirname(os.path.join(out, "styles", rel)), exist_ok=True)
            shutil.copy2(p, os.path.join(out, "styles", rel))
            styles.append(rel)
    wheel_dir = os.path.join(out, "wheels")
    subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--no-deps", "--only-binary=:all:",
                    "--dest", wheel_dir] + APP_WHEELS, check=True)
    wheels = sorted(os.path.basename(p) for p in glob.glob(os.path.join(wheel_dir, "*.whl")))
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump({"version": _version(), "modules": APP_MODULES, "styles": styles, "wheels": wheels,
                   "pyodide_packages": APP_PYODIDE}, f, indent=1)
    # the interface: the desktop app's own page, plus web.js (sends its requests to the worker)
    with open(os.path.join(ROOT, "ui.html"), encoding="utf-8") as f:
        page = f.read()
    head = ('<meta name="description" content="Citrello in your browser: your reference library, checks and '
            'citation styles, with nothing to install.">\n'
            '<link rel="icon" href="/favicon.svg" type="image/svg+xml">\n'
            # installable as an app (its own window and icon): manifest.webmanifest and the icons next to it
            '<link rel="manifest" href="manifest.webmanifest">\n<meta name="theme-color" content="#1d3f8f">\n'
            '<link rel="apple-touch-icon" href="icon-192.png">\n<meta name="apple-mobile-web-app-title" content="Citrello">\n'
            '<script src="/from.js"></script>\n<script src="/handoff.js"></script>\n<script src="web.js"></script>\n'
            '<script src="find.js"></script>\n')
    assert page.count("</head>") == 1
    page = page.replace("</head>", head + "</head>")
    with open(os.path.join(APP_OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    # settings made at deploy (GitHub repository variables): Citrello's Mendeley app (its ID is public by design)
    with open(os.path.join(APP_OUT, "config.json"), "w") as f:
        json.dump({"mendeley_client_id": os.environ.get("MENDELEY_CLIENT_ID", "").strip()}, f)
    # the browser button's pop-up: the desktop app's clip.html, answered by the open Citrello tab (or its own worker)
    with open(os.path.join(ROOT, "clip.html"), encoding="utf-8") as f:
        clip = f.read()
    assert clip.count("</head>") == 1
    clip = clip.replace("</head>", '<script>window.CITRELLO_CLIP = true;</script>\n<script src="web.js"></script>\n</head>')
    with open(os.path.join(APP_OUT, "clip.html"), "w", encoding="utf-8") as f:
        f.write(clip)
    print(f"Web app ready in {APP_OUT}: {len(APP_MODULES)} modules, {len(styles)} style files, {len(wheels)} wheels")


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(os.path.join(OUT, "styles"))
    for m in MODULES:
        shutil.copy2(os.path.join(ROOT, m), OUT)
    styles = []
    for p in sorted(glob.glob(os.path.join(ROOT, "styles", "*.csl"))):
        shutil.copy2(p, os.path.join(OUT, "styles"))
        styles.append(os.path.basename(p))
    wheel_dir = os.path.join(OUT, "wheels")
    subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--no-deps", "--only-binary=:all:",
                    "--dest", wheel_dir] + WHEELS, check=True)
    wheels = sorted(os.path.basename(p) for p in glob.glob(os.path.join(wheel_dir, "*.whl")))
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        json.dump({"version": _version(), "modules": MODULES, "styles": styles, "wheels": wheels}, f, indent=1)
    print(f"Web checker ready in {OUT}: {len(MODULES)} modules, {len(styles)} styles, {len(wheels)} wheels")
    build_app()
    build_engine()


if __name__ == "__main__":
    main()
