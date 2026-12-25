# Destiny

I've always liked playing Age of Empires II. For my BYOP project, I wanted to see if a computer opponent could adjust to how fast you build up and give you a closer game. I built my bot, **Neo**, for 0 A.D. using the game's built-in bot, Petra, as a starting point.

## What I built

- **Petra Observable** plays like Petra and saves what it sees while scouting, such as enemy troops, buildings, and workers.
- **Neo** uses what it sees to decide how much priority to give to training villagers. I check how well it's doing by comparing how many villagers Neo and its opponent train over the same period.
- **Neo Training** tries different villager training priorities and learns which ones help it keep pace.

## How to try it on Windows

1. Install 0 A.D. 0.28.0 and download this repo.
2. Copy the [petra-observable folder](projects/petra-observable) into `Documents\My Games\0ad\mods`.
3. In 0 A.D., go to **Settings → Mod Selection**, enable **Petra Observable**, and choose **Save and Restart**.
4. Start a skirmish with **Reveal Map** off and choose **Neo** or **Neo Training** as the AI.

If you want to save match data or run several training games in a row, follow the [setup guide](projects/README.md).

## What's next

I want to test Neo across more matches and see if it can adjust how it trains soldiers and where it sends workers to gather resources.

## Project reports

- [Original proposal](Original%20Proposal.pdf)
- [Mid-evaluation report](Mid%20Evaluation%20Report.pdf)
