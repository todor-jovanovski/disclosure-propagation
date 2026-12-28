# Running the live system

The live system runs on the machine with the GPU as services of the user's own systemd ([ADR-0021](../docs/adr/0021-deployment.md)), so nothing needs root and other users are untouched.

| Unit | What it runs |
|---|---|
| `disprop-model.service` | The Research model's server, vLLM on one GPU |
| `disprop-api.service` | The API the app reads |
| `disprop-live.service` | The live loop: EDGAR, headlines, calendars, prices, pushes |
| `disprop-forecast.service` | The live forecasts and the Prospective forecast log |
| `disprop-check.timer` | Every quarter of an hour, `disprop live check` |
| `disprop-backup.timer` | Every night, `disprop backup` |

## Installing

1. Clone the repository to `~/thesis`, run `uv sync`, and fill in `.env` from `.env.example`.
2. Write `~/.config/disprop/deploy.env`:

   ```sh
   # The GPU this system may use, and the address of the private network the phone reaches.
   CUDA_VISIBLE_DEVICES=0
   DISPROP_API_HOST=<the machine's Tailscale address>
   DISPROP_BACKUP_TO=<a folder on storage of your own>
   ```

3. Install and start the units:

   ```sh
   mkdir -p ~/.config/systemd/user
   cp deploy/*.service deploy/*.timer ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now disprop-api disprop-live disprop-check.timer disprop-backup.timer
   loginctl enable-linger   # keep them running after logging out
   ```

4. Once the Research model may run on the GPU: `systemctl --user enable --now disprop-model`.
5. Once the Final holdout is opened and `disprop forecast train` has fitted the product's models: `systemctl --user enable --now disprop-forecast`.

The phone reaches the API only over the private network: `DISPROP_API_HOST` is never a public address, and every request carries the device token.

## Looking after it

- `systemctl --user status 'disprop-*'` and `journalctl --user -u disprop-live -f`.
- `uv run disprop live check` prints what is wrong, as the app's Settings screen does.
- `uv run disprop forecast verify-log` checks the forecast log against the hashes in git; push the commits the forecast service makes, since a push is what dates them for others.
- To hand the GPU to someone else: `systemctl --user stop disprop-model`.
  Filings accepted meanwhile wait, and are read in order when it returns.
