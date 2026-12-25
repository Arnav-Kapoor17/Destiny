import { PetraBot } from "simulation/ai/petra/_petrabot.js";

export class NeoBot extends PetraBot
{
	OnUpdate(sharedScript)
	{
		if (!this.gameFinished && this.canPlay && this.gameState.playerData.state === "active")
		{
			const recorder = SimEngine.QueryInterface(Sim.SYSTEM_ENTITY, Sim.IID_PetraObservation);
			const baseline = this.Config.priorities.villager;
			const priority = recorder.ResolveNeoPriority(this.player, baseline, !!this.HQ.emergencyManager.hasEmergency);
			if (priority !== this.queueManager.getPriority("villager"))
				this.queueManager.changePriority("villager", priority);
		}
		super.OnUpdate(sharedScript);
	}
}
