# sa_patches

Patches for **SA_Patcher** (GTA San Andreas PS3, BLUS31584): the program downloads this folder at start-up and builds a
signed EBOOT.BIN from the user's own original EBOOT.

- `NN_<id>.json`: one patch each (name, `version`, summary, needs / conflicts, scripts and their arguments).
- `ghidra/scripts/`: the patch scripts (Python; they edit the decrypted EBOOT).
- `frozen/`: recorded result of the grass patches, so no game files are needed.
- `toolcache/`: recorded assembler output, so no compiler is needed.
- `slots.json`: fixed code address of each script in the new code segment.
- `manifest.json`: every file with its SHA-1 and every patch's version. SA_Patcher compares it with its local copy and
  downloads only what changed.

No game files are stored here. Each user supplies their own EBOOT.BIN.
