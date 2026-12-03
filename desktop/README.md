# Linux activity widgets

The Rust interfaces show public GitHub contributions, Codeforces submissions and LeetCode submissions/problem totals. No cookies or account tokens are used. Provider availability and public profile settings affect fetching; cached data remains available offline.

Build `../native/` with `cargo build --release --locked`. Copy backend.py into `~/.local/share/laptop-activity/`, copy config.example.json to `~/.config/laptop-activity/config.json`, and replace the sample usernames with your public handles. Preserve an existing config instead of replacing it. Python 3 is required for the short-lived adapters.

```sh
mkdir -p ~/.local/share/laptop-activity ~/.config/laptop-activity
cp backend.py ~/.local/share/laptop-activity/backend.py
# For a new installation only, then edit the copied JSON with your handles:
cp -n config.example.json ~/.config/laptop-activity/config.json
cd ../native
python3 install_native.py --mode activity
systemctl --user import-environment DISPLAY XAUTHORITY
systemctl --user start laptop-activity@github.service laptop-activity@codeforces.service laptop-activity@leetcode.service
```

On an existing installation, existing Applications launchers continue to work. Each widget has its own menu and saved geometry. See the native README for offline use, tests, memory results and rollback.
