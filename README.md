# Destiny

Destiny adds Petra Observable and Neo to 0 A.D. Petra Observable records what it scouts. Neo also records its own economy and army and can use a Q-table to pace villager production.

- [Mid Evaluation Report (PDF)](Mid%20Evaluation%20Report.pdf)
- [Destiny mod source](projects/petra-observable)

### Build a portable Windows ZIP

With 0 A.D. 0.28.0 already installed on Windows, double-click **Build Destiny Windows Bundle.cmd** in this repository's extracted folder. If prompted, choose the installed game's `binaries\system\pyrogenesis.exe`. The packager creates a ZIP that opens the game with Destiny enabled. The bundle runs with sound disabled. See [the portable bundle guide](WINDOWS-BUNDLE.md) for launch and training instructions.

Choose **Neo** or **Neo Training** in 0 A.D. 0.28.0. Petra Observable continues to support 0.27.0 and 0.28.0. To update, close 0 A.D. and copy `projects/petra-observable` over the installed mod folder so you keep any existing `neo_policy.json`. Keep the Python scripts and Windows launchers together in the repository root. The exporter reads earlier recordings with their original columns.

When updating, run the new **Enable Destiny Auto Export.cmd** while 0 A.D. is closed. It updates the background watcher and prepares the opponent Q-tables from your saved matches before you reopen the game.

## Set up automatic exports on Windows

1. Copy the `petra-observable` folder from `projects` into `Documents\My Games\0ad\mods`. Check that `mod.json` is directly inside the copied folder.
2. Double-click **Enable Destiny Auto Export.cmd** in the project folder. It starts the watcher for your Windows account and sets it to start again when you sign in. It uses your existing Python installation.
3. In 0 A.D., open **Settings → Mod Selection**, enable **Petra Observable**, then choose **Save and Restart**.
4. Start a skirmish. Keep **Reveal Map** off. Select **Neo Training** against a controlled opponent to collect Q-learning data, or select **Neo** to play with the current policy.

The watcher looks for completed matches in the game log about once a second. It exports the matches, then updates the opponent Q-tables for the next fresh match. It uses training windows with known opponents from your export history. If you exit a match early, the watcher archives its segment when it sees the next recording or when 0 A.D. closes.

To check the watcher, open `%LOCALAPPDATA%\Destiny\AutoExport\status.log`. Double-click **Disable Destiny Auto Export.cmd** to stop automatic exports and remove startup for your account. Your exported data and trained policy stay on disk.

### Run a headless training batch

Double-click **Run Neo Training Batch.cmd** in the project folder. Enter the number of matches and choose Petra or Petra Observable. The launcher looks for 0 A.D. in its usual install locations and asks you to select `pyrogenesis.exe` if needed. An existing Destiny 0.2.6 mod installation is sufficient.

The batch runs Neo Training on Magadha without a game window. It picks fresh map and AI seeds and randomly selects civilizations for each game. It uses the same match archive and opponent Q-tables as normal play and rebuilds the policy between matches. Batch progress appears in the launcher window and engine console output is saved under `destiny-data/batches`. The batch uses separate game log files, so the normal watcher can keep running.

Press **Ctrl+C** to stop. Complete learning windows recorded before a stop or timeout are exported when available. The default wall-clock limit is ten minutes per match. Timeouts are recorded as incomplete matches. Each match still trains the table for the selected AI. Human-opponent tables are trained from matches against those people.

### Manual export

You can also run the exporter directly. Export before launching 0 A.D. again, while the recording is still in the game log.

```powershell
py -3 export_observations.py
```

The exporter requires Python 3 and uses the standard library. By default it reads `%LOCALAPPDATA%\0ad\logs\mainlog.html` and writes to `Documents\My Games\0ad\destiny-data\matches`. Pass `--log` for a different log. A custom `--output` exports the data separately and leaves the installed policy intact. Add `--policy-output` to train a policy from that custom dataset and save it to the path you specify.

## Neo

- `own_state.csv` records Neo every 30 seconds. It includes resource stockpiles, population, phase, gatherers, idle troops, fighting troops, and villagers queued and trained. The `resources` column keeps all resource types. `villagers_queued` counts civilian workers in building production queues. `villagers_trained` counts civilian worker completions since the recording segment started. Join it to `observations.csv` on match ID, time, and Neo's player slot.
- `neo_decisions.csv` shows the actual villager priority applied for a decision window. The policy state combines Neo's phase, its recent civilian-worker production, and the scouted enemy trend. When scouting is sparse, the trend is `unknown` and Neo can use learned values for that state. Regular Neo uses stock priority when the policy has no value for the current state or Petra detects an emergency.
- **Neo Training** explores villager queue priorities at 85%, 100%, or 110% of stock. It starts choosing actions once it has two minutes of its own production history. After each complete two-minute window with an applied action, the same single opponent, and no emergency, it updates its in-match Q-table before picking the next action. It uses a learning rate of 0.05 and a discount factor of 0.9. The reward is the negative absolute difference between the two players' completed civilian workers. The opponent's actual training count is used only to score the action in training. Use one controlled opponent for pacing.
- `neo_updates.csv` shows each online update's old Q-value, reward, target, and new Q-value. Game saves preserve the learned table and loading starts a fresh recording segment. `neo_transitions.csv` supplies the same experience to offline training.
- The watcher and the manual exporter rebuild the opponent Q-tables in `simulation/data/neo_policy.json`. AI opponents use their 0 A.D. AI ID, so Petra and Petra Observable learn separately. Named human opponents use their in-game name and can move between slots. An unnamed opponent uses their slot. Use distinct names for distinct people. Each opponent starts with the default policy until there are training windows for that opponent.
- Earlier recordings with an AI ID in `match.json` are included automatically. Older human recordings without an identity cannot be assigned to a person's table. New Neo exports show `opponent_key` in decisions, transitions, and online updates. Both Neo modes use the selected opponent's offline table. **Neo** keeps it fixed and **Neo Training** updates its own copy during the game. Networked games use the host's starting tables for the selected players. `train_neo.py` is available for experiments with different training settings.

## Data

- `observations.csv` contains one row per observing bot and current enemy at each 30-second sample. It includes counts of visible units, military units, gatherers, completed buildings, and foundations, plus counts by template and area. A military unit can also be gathering.
- `working_gatherers` counts each visible unit once while it travels to a resource, harvests, hunts for a gather order, or returns a load. `active_gatherers` counts units currently harvesting. Both counts appear in the totals and in `counts_by_cell`. Recordings made before 0.1.2 have the harvesting count only.
- `match.json` contains the map, player slots, civilizations, difficulty, and winners. A stopped match without a result has status `incomplete`. Loading a save starts a new recording.
- `last_contact_ms` is the last sample at which the bot saw a unit, building, or foundation belonging to that opponent. An empty value means the bot has yet to record a sighting. `first_seen_types` records new unit and building types at the time of the sample.
- The CSV's list and object columns contain JSON. Entries in `visible_cells` identify grid cells whose centres were visible at the sample. `counts_by_cell` locates the observed entities, including those near the edges of visible areas. Compare counts in cells covered at both times when estimating growth. A count of zero means nothing was seen in that sample.

The game writes records to its local log as it samples the match. Exporting the same finished recording again reuses its dataset folder. Petra Observable uses 0 A.D.'s built-in Petra decision code.
