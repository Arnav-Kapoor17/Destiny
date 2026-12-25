function PetraObservation() {}

PetraObservation.prototype.Schema = "<empty/>";

PetraObservation.prototype.Init = function()
{
	this.match = undefined;
	this.nextSampleMs = 0;
	this.sightings = {};
	this.neo = null;
	this.savedNeoTables = {};
};

// Resume learned values from saves, with a fresh recording and decision window.
PetraObservation.prototype.Serialize = function()
{
	const tables = this.neo?.SaveOnlineTables() ?? this.savedNeoTables;
	return Object.keys(tables).length ? { "neoProfileTables": tables } : {};
};

PetraObservation.prototype.Deserialize = function(data)
{
	this.Init();
	this.savedNeoTables = data?.neoProfileTables ?? {};
};

PetraObservation.prototype.intervalMs = 30000;
PetraObservation.prototype.cellSize = 64;

PetraObservation.prototype.WriteRecord = function(record)
{
	log("PETRA_OBSERVABLE " + JSON.stringify(record));
};

PetraObservation.prototype.OnGlobalTrainingFinished = function(message)
{
	this.neo?.CountTraining(message);
};

PetraObservation.prototype.ResolveNeoPriority = function(player, baseline, emergency)
{
	return this.neo?.ResolvePriority(player, baseline, emergency) ?? baseline;
};

PetraObservation.prototype.StartMatch = function()
{
	const attributes = typeof InitAttributes === "undefined" ? null : InitAttributes;
	const settings = attributes?.settings;
	const players = settings?.PlayerData;
	const observerBots = ["petra-observable", "neo", "neo-training"];
	if (!players?.some(player => observerBots.includes(player?.AI)))
		return null;

	const observers = [];
	const slots = [];
	for (let id = 1; id < players.length; ++id)
	{
		const slot = players[id];
		if (!slot)
			continue;
		const identity = QueryPlayerIDInterface(id, IID_Identity);
		const name = typeof slot.Name === "string" ? slot.Name.trim() : "";
		const opponentKey = settings.DestinyNeo?.profiles?.[id] ??
			(slot.AI ? "ai:" + slot.AI : name ? "human:" + name : "human-slot:" + id);
		slots.push({
			"id": id,
			"civ": identity.GetCiv(),
			"team": slot.Team ?? null,
			"ai": slot.AI || null,
			"name": slot.AI ? null : name || null,
			"opponent_key": opponentKey,
			"difficulty": slot.AIDiff ?? null,
			"behavior": slot.AIBehavior || null
		});
		if (observerBots.includes(slot.AI))
			observers.push(id);
	}

	const hasTraining = slots.some(slot => slot.ai === "neo-training");
	const hasNeo = hasTraining || slots.some(slot => slot.ai === "neo");
	if (hasNeo && !settings.RevealMap)
		this.neo = new NeoPacing(slots, record => this.WriteRecord(record), this.savedNeoTables, settings.DestinyNeo?.tables);
	this.savedNeoTables = {};

	this.WriteRecord({
		"type": "start",
		"schema": hasNeo ? 7 : 2,
		"time_ms": Engine.QueryInterface(SYSTEM_ENTITY, IID_Timer).GetTime(),
		"map": attributes.map ?? null,
		"map_type": attributes.mapType ?? null,
		"map_seed": settings.Seed ?? null,
		"interval_ms": this.intervalMs,
		"cell_size": this.cellSize,
		"players": slots,
		"observers": observers
	});

	if (settings.RevealMap)
	{
		this.WriteRecord({ "type": "end", "status": "map_revealed", "winners": [] });
		return null;
	}
	return { "observers": observers, "players": slots.map(slot => slot.id) };
};

PetraObservation.prototype.RecordResult = function()
{
	if (!this.match)
		return;

	const states = this.match.players.map(id => [id, QueryPlayerIDInterface(id).GetState()]);
	if (states.some(([, state]) => state === "active"))
		return;

	const time = Engine.QueryInterface(SYSTEM_ENTITY, IID_Timer).GetTime();
	const winners = states.filter(([, state]) => state === "won").map(([id]) => id);
	this.WriteRecord({ "type": "end", "status": winners.length ? "completed" : "draw", "time_ms": time, "winners": winners });
	this.match = null;
	this.neo = null;
};

PetraObservation.prototype.OnGlobalPlayerWon = PetraObservation.prototype.RecordResult;
PetraObservation.prototype.OnGlobalPlayerDefeated = PetraObservation.prototype.RecordResult;

PetraObservation.prototype.OnUpdate = function()
{
	if (this.match === undefined)
		this.match = this.StartMatch();
	if (!this.match)
		return;

	const time = Engine.QueryInterface(SYSTEM_ENTITY, IID_Timer).GetTime();
	if (time < this.nextSampleMs)
		return;

	this.nextSampleMs = (Math.floor(time / this.intervalMs) + 1) * this.intervalMs;
	const range = Engine.QueryInterface(SYSTEM_ENTITY, IID_RangeManager);
	const mapSize = Engine.QueryInterface(SYSTEM_ENTITY, IID_Terrain).GetMapSize();
	for (const observer of this.match.observers)
	{
		const observations = [];
		// The engine enables reveal-all for AI players. Mask that override
		// during these synchronous queries, then restore Petra's setting.
		const revealAll = range.GetLosRevealAll(observer);
		range.SetLosRevealAll(observer, false);
		try
		{
			// A global reveal (for example a cheat) still applies here.
			if (!range.GetLosRevealAll(observer))
			{
				const diplomacy = QueryPlayerIDInterface(observer, IID_Diplomacy);
				const coverage = this.GetCoverage(range, observer, mapSize);
				for (const opponent of this.match.players)
					if (diplomacy.IsEnemy(opponent))
						observations.push(this.Sample(range, time, observer, opponent, coverage));
			}
		}
		finally
		{
			range.SetLosRevealAll(observer, revealAll);
		}
		this.neo?.Sample(range, time, observer, observations);
	}
};

PetraObservation.prototype.GetCoverage = function(range, observer, mapSize)
{
	const visibleCells = [];
	for (let x = 0; x < mapSize; x += this.cellSize)
		for (let z = 0; z < mapSize; z += this.cellSize)
		{
			const centerX = x + Math.min(this.cellSize, mapSize - x) / 2;
			const centerZ = z + Math.min(this.cellSize, mapSize - z) / 2;
			if (range.GetLosVisibilityPosition(centerX, centerZ, observer) === "visible")
				visibleCells.push(x / this.cellSize + ":" + z / this.cellSize);
		}
	return visibleCells;
};

PetraObservation.prototype.Sample = function(range, time, observer, opponent, coverage)
{
	const pair = observer + ":" + opponent;
	const memory = this.sightings[pair] ??= { "time": null, "seenTypes": new Set() };
	const templates = Engine.QueryInterface(SYSTEM_ENTITY, IID_TemplateManager);
	const counts = {
		"units": 0,
		"active_gatherers": 0,
		"working_gatherers": 0,
		"military_units": 0,
		"buildings": 0,
		"foundations": 0
	};
	const units = {};
	const troops = {};
	const buildings = {};
	const foundations = {};
	const areas = {};
	const firstSeen = [];

	for (const entity of range.GetEntitiesByPlayer(opponent))
	{
		const position = Engine.QueryInterface(entity, IID_Position);
		if (!position?.IsInWorld() || Engine.QueryInterface(entity, IID_Mirage))
			continue;
		const point = position.GetPosition2D();
		// Position queries read the current LOS grid. Entity visibility
		// can still be cached from the AI's reveal-all view.
		if (range.GetLosVisibilityPosition(point.x, point.y, observer) !== "visible")
			continue;
		const visibility = Engine.QueryInterface(entity, IID_Visibility);
		if (visibility?.IsActivated() && visibility.GetVisibility(observer, true, true) !== VIS_VISIBLE)
			continue;

		const identity = Engine.QueryInterface(entity, IID_Identity);
		if (!identity)
			continue;
		const isFoundation = !!Engine.QueryInterface(entity, IID_Foundation);
		const isBuilding = identity.HasClass("Structure");
		if (!isFoundation && !isBuilding && !identity.HasClass("Unit"))
			continue;

		const cell = Math.floor(point.x / this.cellSize) + ":" + Math.floor(point.y / this.cellSize);
		const area = areas[cell] ??= {
			"units": 0,
			"active_gatherers": 0,
			"working_gatherers": 0,
			"military_units": 0,
			"buildings": 0,
			"foundations": 0
		};
		const template = templates.GetCurrentTemplateName(entity);
		let kind;
		if (isFoundation || isBuilding)
		{
			kind = isFoundation ? "foundation" : "building";
			const field = isFoundation ? "foundations" : "buildings";
			const types = isFoundation ? foundations : buildings;
			types[template] = (types[template] || 0) + 1;
			++counts[field];
			++area[field];
		}
		else
		{
			kind = "unit";
			units[template] = (units[template] || 0) + 1;
			++counts.units;
			++area.units;
			const unitAI = Engine.QueryInterface(entity, IID_UnitAI);
			const state = unitAI?.GetCurrentState() ?? "";
			if (state.endsWith(".GATHER.GATHERING"))
			{
				++counts.active_gatherers;
				++area.active_gatherers;
			}
			if (IsPetraWorkingGatherer(entity, unitAI, state))
			{
				++counts.working_gatherers;
				++area.working_gatherers;
			}
			if (IsPetraMilitaryUnit(identity))
			{
				troops[template] = (troops[template] || 0) + 1;
				++counts.military_units;
				++area.military_units;
			}
		}

		const sighting = kind + ":" + template;
		if (!memory.seenTypes.has(sighting))
		{
			memory.seenTypes.add(sighting);
			firstSeen.push(sighting);
		}
	}
	if (counts.units + counts.buildings + counts.foundations > 0)
		memory.time = time;

	const observation = {
		"type": "observation",
		"time_ms": time,
		"observer_id": observer,
		"opponent_id": opponent,
		"last_contact_ms": memory.time,
		"map_explored_percent": range.GetPercentMapExplored(observer),
		"visible_cells": coverage,
		"counts_by_cell": areas,
		"first_seen_types": firstSeen,
		"units_by_type": units,
		"military_by_type": troops,
		"buildings_by_type": buildings,
		"foundations_by_type": foundations,
		...counts
	};
	this.WriteRecord(observation);
	return observation;
};

Engine.RegisterSystemComponentType(IID_PetraObservation, "PetraObservation", PetraObservation);
