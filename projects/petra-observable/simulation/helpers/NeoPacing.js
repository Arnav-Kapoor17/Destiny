const NEO_DECISION_INTERVAL_MS = 120000;
const NEO_PRIORITY_MULTIPLIERS = { "normal": 1, "lower": 0.85, "higher": 1.10 };
const NEO_POLICY_PATH = "simulation/data/neo_policy.json";
const NEO_ONLINE_LEARNING_RATE = 0.05;
const NEO_DISCOUNT_FACTOR = 0.9;

function ReadNeoPolicies()
{
	if (!Engine.FileExists(NEO_POLICY_PATH))
		return {};
	try
	{
		const policy = Engine.ReadJSONFile(NEO_POLICY_PATH);
		if (policy?.version === 1)
			return {};
		if (policy?.version === 2 && policy.opponents && typeof policy.opponents === "object")
			return Object.fromEntries(Object.entries(policy.opponents).map(([key, profile]) => [key, profile.q]));
	}
	catch (error)
	{
		warn("Neo could not read its saved Q-table: " + error.message);
		return {};
	}
	warn("Neo is using default priorities because its saved Q-table is unreadable.");
	return {};
}

function IsPetraMilitaryUnit(identity)
{
	return ["Soldier", "CitizenSoldier", "Champion", "Hero", "Siege", "Warship", "Elephant"]
		.some(cls => identity.HasClass(cls));
}

function IsPetraWorkingGatherer(entity, unitAI, state)
{
	return state.startsWith("INDIVIDUAL.GATHER.") ||
		(state.startsWith("INDIVIDUAL.RETURNRESOURCE.") &&
		 Engine.QueryInterface(entity, IID_ResourceGatherer)?.GetMainCarryingType()) ||
		(state.startsWith("INDIVIDUAL.COMBAT.") &&
		 unitAI.GetOrders()[0]?.data?.hunting === true);
}

function IsNeoVillager(template)
{
	return !!template?.ResourceGatherer && !!template.Identity &&
		MatchesClassList(GetIdentityClasses(template.Identity), "Support+Worker");
}

function IsNeoFighting(unitAI, state, diplomacy)
{
	if (state !== "INDIVIDUAL.COMBAT.ATTACKING")
		return false;
	const order = unitAI.GetOrders()[0];
	if (order?.type !== "Attack" || order.data?.hunting || !order.data?.target)
		return false;
	const owner = Engine.QueryInterface(order.data.target, IID_Ownership)?.GetOwner();
	return owner > 0 && diplomacy.IsEnemy(owner);
}

class NeoPacing
{
	constructor(slots, writeRecord, savedTables, startingTables)
	{
		this.writeRecord = writeRecord;
		this.players = {};
		this.trained = {};
		this.villagerTemplates = new Map();

		this.startingTables = startingTables ?? ReadNeoPolicies();
		this.opponentKeys = Object.fromEntries(slots.map(slot => [slot.id, slot.opponent_key]));
		const collectingRewards = slots.some(slot => slot.ai === "neo-training");
		for (const { id, ai } of slots)
		{
			const isNeo = ai === "neo" || ai === "neo-training";
			if (collectingRewards || isNeo)
				this.trained[id] = 0;
			if (isNeo)
			{
				const training = ai === "neo-training";
				this.players[id] = { training, "tables": savedTables[id] ?? {}, "history": [] };
			}
		}
	}

	SaveOnlineTables()
	{
		return Object.fromEntries(Object.entries(this.players)
			.filter(([, neo]) => neo.training)
			.map(([player, neo]) => [player, neo.tables]));
	}

	GetOpponentTable(neo, opponentKey)
	{
		const baseline = this.startingTables[opponentKey] ?? {};
		if (!neo.training)
			return baseline;
		return neo.tables[opponentKey] ??= Object.fromEntries(
			Object.entries(baseline).map(([state, values]) => [state, { ...values }]));
	}

	IsVillagerTemplate(templateName)
	{
		if (!this.villagerTemplates.has(templateName))
		{
			const templates = Engine.QueryInterface(SYSTEM_ENTITY, IID_TemplateManager);
			this.villagerTemplates.set(templateName, IsNeoVillager(templates.GetTemplate(templateName)));
		}
		return this.villagerTemplates.get(templateName);
	}

	CountTraining({ owner, entities })
	{
		if (!Object.hasOwn(this.trained, owner))
			return;
		const templates = Engine.QueryInterface(SYSTEM_ENTITY, IID_TemplateManager);
		for (const entity of entities)
			if (this.IsVillagerTemplate(templates.GetCurrentTemplateName(entity)))
				++this.trained[owner];
	}

	GetOwnState(range, time, player)
	{
		const ownPlayer = QueryPlayerIDInterface(player);
		const technology = QueryPlayerIDInterface(player, IID_TechnologyManager);
		const diplomacy = QueryPlayerIDInterface(player, IID_Diplomacy);
		const resources = ownPlayer.GetResourceCounts();
		const counts = {
			"units": 0,
			"total_gatherers": 0,
			"active_gatherers": 0,
			"working_gatherers": 0,
			"idle_gatherers": 0,
			"military_units": 0,
			"idle_military_units": 0,
			"fighting_military_units": 0,
			"villagers_queued": 0
		};

		for (const entity of range.GetEntitiesByPlayer(player))
		{
			const production = Engine.QueryInterface(entity, IID_ProductionQueue);
			if (production)
				for (const item of production.GetQueue())
					if (item.unitTemplate && this.IsVillagerTemplate(item.unitTemplate))
						counts.villagers_queued += item.count;

			const identity = Engine.QueryInterface(entity, IID_Identity);
			if (!identity?.HasClass("Unit"))
				continue;
			++counts.units;
			const unitAI = Engine.QueryInterface(entity, IID_UnitAI);
			const state = unitAI?.GetCurrentState() ?? "";
			const idle = unitAI?.IsIdle();
			if (Engine.QueryInterface(entity, IID_ResourceGatherer))
			{
				++counts.total_gatherers;
				if (state.endsWith(".GATHER.GATHERING"))
					++counts.active_gatherers;
				if (IsPetraWorkingGatherer(entity, unitAI, state))
					++counts.working_gatherers;
				if (idle)
					++counts.idle_gatherers;
			}
			if (IsPetraMilitaryUnit(identity))
			{
				++counts.military_units;
				if (idle)
					++counts.idle_military_units;
				if (IsNeoFighting(unitAI, state, diplomacy))
					++counts.fighting_military_units;
			}
		}

		return {
			"type": "own_state",
			"time_ms": time,
			"player_id": player,
			"phase": technology?.IsTechnologyResearched("phase_city") ? "city" :
				technology?.IsTechnologyResearched("phase_town") ? "town" : "village",
			"population": ownPlayer.GetPopulationCount(),
			"population_limit": ownPlayer.GetPopulationLimit(),
			"population_cap": ownPlayer.GetMaxPopulation(),
			"food": resources.food ?? 0,
			"wood": resources.wood ?? 0,
			"stone": resources.stone ?? 0,
			"metal": resources.metal ?? 0,
			"resources": { ...resources },
			"villagers_trained": this.trained[player],
			...counts
		};
	}

	GetState(previous, current)
	{
		if (!previous || previous.enemies.length !== 1 || current.enemies.length !== 1)
			return null;
		const [before] = previous.enemies;
		const [after] = current.enemies;
		if (before.opponent_id !== after.opponent_id)
			return null;

		const trained = current.own.villagers_trained - previous.own.villagers_trained;
		const pace = trained < 4 ? "low" : trained < 8 ? "medium" : "high";
		return current.own.phase + "|" + pace + "|" + this.GetEnemyTrend(before, after);
	}

	GetEnemyTrend(before, after)
	{
		const earlierCells = new Set(before.visible_cells);
		const laterCells = new Set(after.visible_cells);
		const shared = [...earlierCells].filter(cell => laterCells.has(cell));
		if (shared.length < 3 || shared.length / (earlierCells.size + laterCells.size - shared.length) < 0.6)
			return "unknown";

		const gatherers = observation => shared.reduce(
			(total, cell) => total + (observation.counts_by_cell[cell]?.working_gatherers ?? 0), 0);
		const earlierGatherers = gatherers(before);
		const laterGatherers = gatherers(after);
		const sawStructures = shared.some(cell =>
			before.counts_by_cell[cell]?.buildings > 0 && after.counts_by_cell[cell]?.buildings > 0);
		if (!sawStructures && !(earlierGatherers > 0 && laterGatherers > 0))
			return "unknown";

		const delta = laterGatherers - earlierGatherers;
		return delta >= 2 ? "rising" : delta <= -2 ? "falling" : "steady";
	}

	ChooseAction(state, table, training)
	{
		const actions = Object.keys(NEO_PRIORITY_MULTIPLIERS);
		if (training && randFloat(0, 1) < 0.25)
			return actions[randIntExclusive(0, actions.length)];

		const values = table[state] ?? {};
		let best = "normal";
		let bestValue = Number.isFinite(values.normal) ? values.normal : -Infinity;
		for (const action of actions)
			if (Number.isFinite(values[action]) && values[action] > bestValue)
			{
				best = action;
				bestValue = values[action];
			}
		return best;
	}

	LearnOnline(q, transition)
	{
		const next = q[transition.next_state] ?? {};
		const known = Object.keys(NEO_PRIORITY_MULTIPLIERS)
			.map(action => next[action]).filter(Number.isFinite);
		const bootstrap = known.length ? Math.max(...known) : 0;
		const values = q[transition.state] ??= {};
		const previous = Number.isFinite(values[transition.action]) ? values[transition.action] : 0;
		const target = transition.reward + NEO_DISCOUNT_FACTOR * bootstrap;
		const updated = previous + NEO_ONLINE_LEARNING_RATE * (target - previous);
		values[transition.action] = updated;

		this.writeRecord({
			...transition,
			"type": "neo_update",
			"q_before": previous,
			"bootstrap_q": bootstrap,
			"target_q": target,
			"q_after": updated,
			"learning_rate": NEO_ONLINE_LEARNING_RATE,
			"discount_factor": NEO_DISCOUNT_FACTOR
		});
	}

	Sample(range, time, player, enemies)
	{
		const neo = this.players[player];
		if (!neo)
			return;
		const own = this.GetOwnState(range, time, player);
		this.writeRecord(own);
		const current = { own, enemies };
		neo.history = neo.history.filter(entry => entry.own.time_ms >= time - NEO_DECISION_INTERVAL_MS);
		const previous = neo.history.find(entry => entry.own.time_ms === time - NEO_DECISION_INTERVAL_MS);
		neo.history.push(current);
		if (time % NEO_DECISION_INTERVAL_MS !== 0 && neo.decision)
			return;

		const opponent = enemies.length === 1 ? enemies[0].opponent_id : null;
		const opponentKey = this.opponentKeys[opponent] ?? null;
		const state = opponentKey ? this.GetState(previous, current) : null;
		const table = state ? this.GetOpponentTable(neo, opponentKey) : null;
		const decision = neo.decision;
		if (neo.training && state && decision?.state && decision.applied && !decision.interrupted &&
		    decision.opponent === opponent && time - decision.time === NEO_DECISION_INTERVAL_MS)
		{
			const ownTrained = own.villagers_trained - decision.ownTrained;
			const opponentTrained = this.trained[opponent] - decision.opponentTrained;
			const transition = {
				"type": "neo_transition",
				"time_ms": time,
				"window_start_ms": decision.time,
				"player_id": player,
				"opponent_id": opponent,
				"opponent_key": opponentKey,
				"state": decision.state,
				"action": decision.action,
				"own_trained": ownTrained,
				"opponent_trained": opponentTrained,
				"reward": -Math.abs(ownTrained - opponentTrained),
				"next_state": state
			};
			this.writeRecord(transition);
			this.LearnOnline(table, transition);
		}
		neo.decision = {
			time, state, opponent, opponentKey,
			"action": state ? this.ChooseAction(state, table, neo.training) : "normal",
			"ownTrained": own.villagers_trained,
			"opponentTrained": neo.training ? this.trained[opponent] : undefined,
			"applied": false,
			"interrupted": false
		};
	}

	ResolvePriority(player, baseline, emergency)
	{
		const decision = this.players[player]?.decision;
		if (!decision)
			return baseline;

		const interrupted = emergency && !decision.interrupted;
		decision.interrupted ||= emergency;
		const action = decision.interrupted ? "normal" : decision.action;
		const priority = Math.max(1, Math.round(baseline * NEO_PRIORITY_MULTIPLIERS[action]));
		if (!decision.applied || interrupted)
		{
			decision.applied = true;
			this.writeRecord({
				"type": "neo_decision",
				"time_ms": Engine.QueryInterface(SYSTEM_ENTITY, IID_Timer).GetTime(),
				"window_start_ms": decision.time,
				"player_id": player,
				"opponent_id": decision.opponent,
				"opponent_key": decision.opponentKey,
				"state": decision.state,
				"action": action,
				"villager_priority": priority,
				"reason": decision.interrupted ? "emergency" : decision.state ? "policy" : "insufficient_scouting"
			});
		}
		return priority;
	}
}

Engine.RegisterGlobal("NeoPacing", NeoPacing);
Engine.RegisterGlobal("IsPetraMilitaryUnit", IsPetraMilitaryUnit);
Engine.RegisterGlobal("IsPetraWorkingGatherer", IsPetraWorkingGatherer);
