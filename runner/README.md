# GunCAD Bench simulator

Runs suppressor simulations in **your own [Modal](https://modal.com) account**. Your designs, results and bill stay there.

GunCAD Bench for Mac sets this up for you in Settings › Connectivity. Without a Mac, install [uv](https://docs.astral.sh/uv/) and run:

```sh
uvx --from https://github.com/jjjrmy/suppressor-sim/releases/download/v1.6.0/gcbench_simulate-1.6.0-py3-none-any.whl gcbench-simulate install
```

It signs you in to Modal, installs the solver and prints a link. Open the link on each device you want to use. Keep it private, because anyone with it can start runs you pay for.

- **Update:** `gcbench-simulate update`
- **Disconnect every device:** `gcbench-simulate reset-key` changes the key and prints a new link. Do this if the link got out.
- **Remove:** `gcbench-simulate remove` keeps your runs and files. Add `--files` to delete them too.

Modal needs a payment method before it lets an account use GPUs. Each run has a time limit. GunCAD Bench shows what a run usually costs and the most it can cost before you start it, and lets you cap it lower.
