# Destiny for Windows

Extract the entire archive to a folder your Windows account can write to, then double-click **Play Destiny.cmd**. The game opens with the Destiny mod enabled. Start a skirmish and select **Neo** or **Neo Training** in an AI slot.

The bundle is based on Wildfire Games' **0 A.D. 0.28.0**. It runs with sound disabled. Save files, settings, logs, and generated policies are stored inside the extracted game folder.

## Optional training tools

With Python 3 installed, double-click **Run Neo Training Batch.cmd** to run headless Neo Training matches. For a match played in the game window, **Export Last Match.cmd** archives its records and updates the portable Q-table. Data goes to `binaries/data/destiny-data`. The batch runner exports its matches automatically.

## Upstream software and data

0 A.D. was developed by Wildfire Games and its contributors. The portable bundle preserves license and attribution files from the base installation. The game engine and gameplay code use the GNU GPL; the game's artwork uses Creative Commons Attribution-ShareAlike. The Destiny mod is supplied separately under `binaries/data/mods/petra-observable`. See the upstream repository and the matching source archive on the GitHub release for source and license details.

- [0 A.D. official website](https://play0ad.com/)
- [0 A.D. source repository](https://gitea.wildfiregames.com/0ad/0ad)
- [Destiny repository and release downloads](https://github.com/Arnav-Kapoor17/Destiny/releases)
