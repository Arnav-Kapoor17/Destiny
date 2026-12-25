GameSettings.prototype.Attributes.DestinyNeo = class DestinyNeo extends GameSetting
{
	onFinalizeAttributes(attributes, playerAssignments)
	{
		const players = attributes.settings.PlayerData;
		if (!players?.some(player => player?.AI === "neo" || player?.AI === "neo-training"))
			return;

		const names = new Map(Object.values(playerAssignments).map(player => [player.player, player.name]));
		const profiles = {};
		for (const [index, player] of players.entries())
		{
			if (!player)
				continue;
			const id = index + 1;
			const displayName = names.get(id) ?? player.Name ?? "";
			const name = (this.settings.isNetworked && Engine.HasXmppClient() ?
				splitRatingFromNick(displayName).nick : displayName).trim();
			profiles[id] = player.AI ? "ai:" + player.AI : name ? "human:" + name : "human-slot:" + id;
		}

		// 0 A.D. runs the same simulation on each client. Use the host's tables for the match.
		const tables = {};
		const path = "simulation/data/neo_policy.json";
		try
		{
			const policy = Engine.FileExists(path) ? Engine.ReadJSONFile(path) : null;
			if (policy?.version === 2)
				for (const key of new Set(Object.values(profiles)))
					if (policy.opponents?.[key]?.q)
						tables[key] = policy.opponents[key].q;
		}
		catch (error)
		{
			warn("Neo could not read its saved Q-tables: " + error.message);
		}
		attributes.settings.DestinyNeo = { profiles, tables };
	}
};
