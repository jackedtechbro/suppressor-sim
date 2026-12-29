# Releasing

A release is two files on GitHub: a small **installer** (a Python wheel) and the **compiled solver**. The installer holds the solver's address and hash, and Modal fetches the solver itself. GunCAD Bench downloads a pinned installer, so nothing reaches its users until Bench changes that pin.

**Publishing and anything on Modal need the maintainer's go-ahead.** Modal bills them, and a release can't be quietly taken back.

## Which numbers change

| Number | Where | Goes up when |
|---|---|---|
| Installer version | `VERSION` in `runner/pack.py` | Every release |
| Solver version | `SOLVER_VERSION` in `src/ssim/__init__.py` | The same setup can give different figures |
| Contract | `VERSION` in `src/ssim/contract.py` | Something Bench relies on changes meaning or goes away. Bench then needs an app update too, so avoid it |

After changing the last two, or `data/`, run `uv run ssim contract`.

## Steps

1. **Raise `VERSION`,** and change the version in the install command in `README.md` and `runner/README.md`. Commit and push to `main`. The wheel copies files from your checkout, so it must be clean and match `main`.
2. **Build the solver:** `uv run modal run runner/compiled.py`. It lands in `runner/build/<commit>`, named after the last commit that changed `solver/src` or `solver/CMakeLists.txt`. Skip this if that folder already exists.
3. **Test the solver on an H100** if `ssim_solver` differs from the last release's (compare with `shasum -a 256`). The same file doesn't need testing again. All tests have to pass:

   ```sh
   uv run python -c "
   from ssim.cloud import app
   print(app.launch('solver_tests', 'h100', 0.5, [], True, 'release-tests').get()['tail'])"
   ```

4. **Pack both files,** with the address the solver is going to have:

   ```sh
   uv run python runner/pack.py runner/build/<commit> https://github.com/jjjrmy/suppressor-sim/releases/download/v<version>/gcbench-simulate-solver-<commit>.tar.gz
   ```

5. **Publish** both files from `runner/dist` with `gh release create v<version> --target <pushed commit>`. The tag must hold the source the files were made from, because the AGPL requires it. Put both SHA-256 hashes in the notes.
6. **Check it without a login:** download both files, compare the hashes, and run the installer with `--help`.
7. **Update Bench:** the installer's address, version and SHA-256, and the contract if it changed. Its guide is `docs/suppressor-sim.md` in its own repo.

**Never replace a file in a published release.** Its hash is pinned in the installer and in Bench. Make a new version instead.

A stopped run can't be resumed once the solver's commit changes. Say so in the notes when it does.
