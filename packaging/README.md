# Building KUDOS binaries locally

CI builds these on every push to `main` and on tags (see
`.github/workflows/build.yml`). To reproduce a build locally:

## Linux

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -c packaging/constraints.txt pyinstaller
.venv/bin/pyinstaller --noconfirm --clean packaging/kudos.spec
./dist/kudos --version
```

The binary is `dist/kudos` (onefile). CI builds it on Ubuntu 22.04, so it
requires **glibc 2.35 or newer** (Ubuntu 22.04+, Debian 12+, current Arch).

## Windows

```powershell
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt -c packaging/constraints.txt pyinstaller
.venv\Scripts\pyinstaller --noconfirm --clean packaging\kudos.spec
.\dist\kudos.exe --version
```

The binary is `dist\kudos.exe` (unsigned onefile console app). Run it in
Windows Terminal for best results.

## What gets bundled

- `kudos/presets/*.md` are added as data next to the frozen package.
- `collect_all("textual")` pulls in Textual's data and hidden imports.
- Clean outputs with `rm -rf build dist` (Linux) or
  `Remove-Item -Recurse build,dist` (Windows) between builds if anything looks
  stale.
