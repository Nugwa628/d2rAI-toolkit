// missile-sweep: TEST-ONLY plugin for testing/missile_sweep.py (the live layer of assetkit.fx.missile_audit). Never ship it.
//
//   msweep <missile row> [player|monster] [skill id] [flags]
//
// makes one missile of that missiles.txt row on the client with ClientCreateMissile, the function a skill's cltdofunc
// calls in play (d2r::api.clientCreateMissile; the server's CreateMissile is no use here: a missile it makes never
// reaches the client, see Run). It starts 5 subtiles screen-right of the local player and flies further screen-right
// (sweep::PathFrom). Owner `player` is the client's player unit; `monster` is the nearest living client monster,
// preferring one off screen (25+ subtiles away) so it does not move through the frames the driver compares. `skill`
// goes into the missile params (the skill that fires it in play), so skill-filtered HD layers behave as in play;
// `flags` overrides MissileParams::flags (calibration only).
//
// The console thread only parses; the work runs on the UI thread (ThreadService::runOnUiThread, the client's
// update). Every engine address is a signature entry (no fixed RVA); the image gate accepts only build 93847 and the
// loader 1.4.0 image of the same compile, and on any other image the plugin loads, logs it and leaves the command
// off (ADR 0004).
// No per-event disk logging: each command's reply is one console line and one plugin-log line, nothing else.
#include <D2RLPlugin/api.h>

#include "build_guard.h"
#include "crash_guard.h"
#include "d2r.h"
#include "log.h"
#include "sweep_args.h"

#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iterator>

#ifndef MODKIT_PLUGIN_NAME
#define MODKIT_PLUGIN_NAME "missile-sweep"
#endif
#ifndef MODKIT_PLUGIN_VERSION
#define MODKIT_PLUGIN_VERSION "0.1.0"
#endif

namespace {

using d2r::At;
using d2r::Game;
using d2r::Unit;

constexpr uint32_t Build93847 = 0x6ab3782c;
constexpr uint32_t Loader140 = 0x69a774a9;  // same compile as 93847 (signatures.h, Cache69a774a9)

const D2RL::PluginContext* g_context = nullptr;
const D2RL::ThreadService* g_threads = nullptr;
bool g_on = false;
char g_off[200] = "";

constexpr D2RL::PluginInfo Info {
	.infoSize    = D2RL::PluginInfoSize,
	.abiVersion  = D2RL_PLUGIN_ABI_VERSION,
	.id          = MODKIT_PLUGIN_NAME,
	.name        = MODKIT_PLUGIN_NAME,
	.version     = MODKIT_PLUGIN_VERSION,
	.author      = "d2r-modkit",
	.description = "TEST ONLY: creates one missile on command for the missile HD sweep.",
	.flags       = D2RL::PluginFlags::Shared | D2RL::PluginFlags::ModScopedOnly | D2RL::PluginFlags::NativeHooks,
};

sigscan::Entry* const Uses[] = {&d2r::sig::ClientCreateMissile, &d2r::sig::MissileCount, &d2r::sig::UnitDataFlag,
                                &d2r::sig::LocalPlayerSlot, &d2r::sig::ClientPlayer, &d2r::sig::ClientUnits,
                                &d2r::sig::RecordOffsets};

void Say(const char* fmt, ...) noexcept {
	char line[300];
	va_list ap;
	va_start(ap, fmt);
	std::vsnprintf(line, sizeof(line), fmt, ap);
	va_end(ap);
	if (g_context != nullptr) {
		g_context->WriteConsoleMessage(line);
	}
	// One line per command (the harness does not capture plugin console lines): the driver reads the reply here.
	// Commands come from the driver, a few per second at most; no game event writes to the log.
	plog::Info("%s", line);
}

auto Dist2(Unit* unit, int32_t x, int32_t y) noexcept -> int64_t {
	int32_t ux = 0, uy = 0;
	if (!d2r::UnitXY(unit, &ux, &uy)) {
		return -1;
	}
	return static_cast<int64_t>(ux - x) * (ux - x) + static_cast<int64_t>(uy - y) * (uy - y);
}

// The nearest living client monster, preferring one 25+ subtiles away (off screen, so it does not walk through the
// frames the driver compares). shortcut: a player's pets are not skipped (the sweep character has none); skip them
// with their owner if a sweep ever runs with summons.
auto PickMonster(int32_t px, int32_t py) noexcept -> Unit* {
	using namespace d2r::rva;
	const auto* table = reinterpret_cast<Unit* const*>(d2r::sig::ClientUnits.address + UnitMonster * 128 * 8);
	constexpr int64_t Far = 25 * 25;
	Unit* nearest = nullptr;
	Unit* farNearest = nullptr;
	int64_t best = INT64_MAX, bestFar = INT64_MAX;
	for (int bucket = 0; bucket < 128; ++bucket) {
		for (Unit* unit = table[bucket]; unit != nullptr; unit = At<Unit*>(unit, UnitListNext)) {
			const int32_t mode = At<int32_t>(unit, UnitMode);
			if (At<int32_t>(unit, UnitType) != UnitMonster || mode == MonModeDeath || mode == MonModeDead) {
				continue;
			}
			const int64_t d = Dist2(unit, px, py);
			if (d < 0) {
				continue;
			}
			if (d < best) {
				best = d;
				nearest = unit;
			}
			if (d >= Far && d < bestFar) {
				bestFar = d;
				farNearest = unit;
			}
		}
	}
	return farNearest != nullptr ? farNearest : nearest;
}

// UI thread: the client's own missile, made by ClientCreateMissile as a skill's cltdofunc makes it in play. The
// server's CreateMissile is not used: a server missile made that way never reaches the client (seen live with flags
// 0x21, 0x820 and 0x821: the server unit exists, the client's missile table never gets it).
void Run(const D2RL::PluginContext*, void* user) noexcept {
	using namespace d2r::rva;
	const sweep::Args args = sweep::Unpack(reinterpret_cast<uintptr_t>(user));
	Unit* player = d2r::Engine<Unit* (*)(uint32_t) noexcept>(d2r::sig::ClientPlayer)(
	    d2r::Engine<uint32_t (*)() noexcept>(d2r::sig::LocalPlayerSlot)());
	int32_t px = 0, py = 0;
	if (player == nullptr || !d2r::UnitXY(player, &px, &py)) {
		Say("msweep: FAIL row %d: no player on the client", args.row);
		return;
	}
	const uint32_t dataFlag = d2r::api.unitDataFlag(player);
	if (!d2r::ValidMissile(dataFlag, args.row)) {
		Say("msweep: FAIL row %d: not a missiles.txt row (%d rows)", args.row, d2r::api.missileCount(dataFlag));
		return;
	}
	Unit* owner = args.owner == sweep::Owner::Monster ? PickMonster(px, py) : player;
	if (owner == nullptr) {
		Say("msweep: FAIL row %d: no living monster on the client to own it", args.row);
		return;
	}
	const sweep::Path path = sweep::PathFrom(px, py);
	d2r::MissileParams params;
	std::memset(&params, 0, sizeof(params));
	// default: start at x/y (D2R's srvdo 102 / 117), aimed at targetX/targetY
	params.flags = args.flags >= 0 ? static_cast<uint32_t>(args.flags) : 0x21;
	params.owner = owner;
	params.origin = player;
	params.missile = args.row;
	params.x = path.x;
	params.y = path.y;
	params.targetX = path.targetX;
	params.targetY = path.targetY;
	params.skill = args.skill;
	params.skillLevel = 1;
	Unit* missile = d2r::api.clientCreateMissile(&params, 0);
	Say("msweep: %s row %d flags 0x%x owner %s class %d id %u skill %d at %d,%d missile id %u", missile != nullptr ? "OK" : "FAIL",
	    args.row, params.flags, sweep::OwnerNames[static_cast<int>(args.owner)], At<int32_t>(owner, UnitClassId),
	    At<uint32_t>(owner, UnitIdField), args.skill, path.x, path.y,
	    missile != nullptr ? At<uint32_t>(missile, UnitIdField) : 0u);
}

auto Command(D2R::Game::Client*, const D2RL::ConsoleCommandContext* command, void*) noexcept -> D2RL::ConsoleCommandResult {
	if (command == nullptr || command->plugin == nullptr) {
		return D2RL::ConsoleCommandResult::Failed;
	}
	if (!g_on) {
		Say("msweep: off: %s", g_off);
		return D2RL::ConsoleCommandResult::Handled;
	}
	sweep::Args args;
	if (!sweep::Parse(command->args, &args)) {
		Say("msweep: usage: msweep <missile row> [player|monster] [skill id] [flags]");
		return D2RL::ConsoleCommandResult::Handled;
	}
	if (g_threads->runOnUiThread(g_context, Run, reinterpret_cast<void*>(sweep::Pack(args))) !=
	    D2RL::Threads::Result::Success) {
		Say("msweep: FAIL row %d: could not queue it on the UI thread", args.row);
	}
	return D2RL::ConsoleCommandResult::Handled;
}

}  // namespace

D2RL_PLUGIN_EXPORT auto D2RLoaderGetPluginInfo() noexcept -> const D2RL::PluginInfo* {
	return &Info;
}

D2RL_PLUGIN_EXPORT auto D2RLoaderLoadPlugin(const D2RL::PluginContext* context) noexcept -> bool {
	if (context == nullptr) {
		return false;
	}
	g_context = context;
	plog::Init(context, MODKIT_PLUGIN_NAME);
	crash_guard::Install(MODKIT_PLUGIN_VERSION, context->exeBase);
	const uint32_t stamp = build_guard::ImageStamp(context->exeBase);
	const build_guard::Policy policy {.gameStamp = stamp == Build93847 ? Build93847 : Loader140};
	char image[200];
	build_guard::Describe(image, sizeof(image), stamp, context->buildVersion, policy);
	plog::Info("%s loaded (TEST ONLY, %s)", MODKIT_PLUGIN_VERSION, image);
	// The gate is checked here, not through Bind's policy: a policy also pins D2RCore's stamp for the cache rows, and
	// the 1.4.0 row (RecordOffsets) has none
	const bool known = build_guard::Matches(stamp, policy);
	if (known) {
		d2r::Bind(context->exeBase);
	}
	if (!known) {
		std::snprintf(g_off, sizeof(g_off), "unknown game image 0x%08x", stamp);
	} else if (context->QueryService(&g_threads) != D2RL::ServiceQueryResult::Success ||
	           !D2RL::HasThreadServiceField(g_threads, D2RL::ThreadServiceRequiredSize)) {
		std::snprintf(g_off, sizeof(g_off), "no SDK thread service");
	} else {
		for (const sigscan::Entry* e : Uses) {
			if (e->state != sigscan::State::Ok) {
				std::snprintf(g_off, sizeof(g_off), "entry %s %s", e->name, sigscan::StateText(e->state));
				break;
			}
		}
	}
	g_on = g_off[0] == '\0';
	plog::Info("msweep %s%s", g_on ? "on" : "off: ", g_off);
	return context->RegisterConsoleCommand("msweep", Command, "TEST ONLY: msweep <missile row> [player|monster] [skill id] [flags]");
}

D2RL_PLUGIN_EXPORT void D2RLoaderUnloadPlugin() noexcept {
	crash_guard::Remove();
	g_context = nullptr;
}
