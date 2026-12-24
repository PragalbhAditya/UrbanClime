# SOLWEIG runner

A small program that runs [SOLWEIG](https://github.com/UMEP-dev/solweig) on a folder of files. SOLWEIG is under the GNU General
Public License, version 3, so this folder is too. The rest of UrbanClime isn't part of this program: it starts it, gives it files
and reads files back.

```sh
uv sync --frozen
uv run python run.py <folder>
```

`run.py` lists the files. [How UrbanClime uses it](../../docs/scientific-methodology/outdoor-heat.md)
