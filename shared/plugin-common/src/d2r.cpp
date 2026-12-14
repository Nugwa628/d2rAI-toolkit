// Resolves the shared signature entries on the running image and binds d2r.h's function table from them.
#include "d2r.h"

#include "build_guard.h"
#include "log.h"

#include <D2RLPlugin/core_exports.h>

#include <cstdio>
#include <iterator>

namespace d2r {

Api api {};
uint64_t imageBase = 0;

namespace {

const char* g_imageGuardFailure = nullptr;
std::optional<uint32_t> g_coreStamp;

template <typename Fn>
void BindOne(Fn& slot, const sigscan::Entry& entry) noexcept {
	slot = Engine<Fn>(entry);
}

// One log line: how the entries resolved, and the first ones that did not.
void LogEntries(uint32_t stamp) noexcept {
	size_t ok = 0, cached = 0;
	char failed[700] = "";
	size_t used = 0;
	for (const sigscan::Entry* e : sig::Shared) {
		ok += e->state == sigscan::State::Ok ? 1 : 0;
		cached += e->cached ? 1 : 0;
		if (e->state != sigscan::State::Ok && used + 1 < sizeof(failed)) {
			const int n = std::snprintf(failed + used, sizeof(failed) - used, "%s%s %s", used == 0 ? "" : ", ", e->name,
			                            sigscan::StateText(e->state));
			used = n < 0 ? sizeof(failed) : used + static_cast<size_t>(n);
		}
	}
	const size_t all = std::size(sig::Shared);
	if (ok == all) {
		plog::Info("engine addresses: %zu/%zu on image 0x%08x (%zu from the build cache)", ok, all, stamp, cached);
	} else {
		plog::Warn("engine addresses: %zu/%zu on image 0x%08x (%zu from the build cache); parts using the others stay "
		           "off: %s", ok, all, stamp, cached, failed);
	}
}

auto BindImage(uint64_t exeBase, const build_guard::Policy* policy,
               std::span<const sigscan::Cache> caches) noexcept -> bool {
	imageBase = 0;
	api = {};
	g_imageGuardFailure = nullptr;
	g_coreStamp.reset();
	const uint32_t stamp = build_guard::ImageStamp(static_cast<uintptr_t>(exeBase));
	if (policy != nullptr) {
		using namespace D2RL::CoreExports;
		const HMODULE core = GetModuleHandleA(CoreDllName);
		const uint32_t coreStamp = build_guard::ImageStamp(reinterpret_cast<uintptr_t>(core));
		const char* version = nullptr;
		if (core != nullptr) {
			const FARPROC proc = GetProcAddress(core, VersionInfo.name);
			if (proc != nullptr) {
				version = reinterpret_cast<VersionFn>(proc)();
			}
		}
		plog::Info("D2RCore image 0x%08x, loader version %s", coreStamp, version != nullptr ? version : "unavailable");
		if (!build_guard::Matches(stamp, *policy)) {
			g_imageGuardFailure = "game image stamp mismatch";
		} else if (!build_guard::MatchesCore(coreStamp, *policy)) {
			g_imageGuardFailure = "D2RCore image stamp missing or unaccepted";
		}
		if (g_imageGuardFailure != nullptr) {
			plog::Warn("%s (game image 0x%08x, expects 0x%08x); all parts off", g_imageGuardFailure, stamp,
			           policy->gameStamp);
			sigscan::Resolve(sig::Shared, std::size(sig::Shared), 0, nullptr, 0);
			return false;
		}
		g_coreStamp = coreStamp;
	}
	sigscan::Resolve(sig::Shared, std::size(sig::Shared), stamp != 0 ? exeBase : 0, caches.data(), caches.size(),
	                 g_coreStamp);
	BindOne(api.getSkillRecord, sig::GetSkillRecord);
	BindOne(api.evalSkillCalc, sig::EvalSkillCalc);
	BindOne(api.skillTargetXY, sig::SkillTargetXY);
	BindOne(api.skillTargetUnit, sig::SkillTargetUnit);
	BindOne(api.createMissile, sig::CreateMissile);
	BindOne(api.missileRecord, sig::MissileRecord);
	BindOne(api.missileCount, sig::MissileCount);
	BindOne(api.unitSeed, sig::UnitSeed);
	BindOne(api.setUnitSkillFlag, sig::SetUnitSkillFlag);
	BindOne(api.applyMeleeHit, sig::ApplyMeleeHit);
	BindOne(api.unitStat, sig::UnitStat);
	BindOne(api.unitStatNoParam, sig::UnitStatNoParam);
	BindOne(api.summonPet, sig::SummonPet);
	BindOne(api.setPetLevel, sig::SetPetLevel);
	BindOne(api.petSkillStats, sig::PetSkillStats);
	BindOne(api.addPetToParty, sig::AddPetToParty);
	BindOne(api.pickSkillMissile, sig::PickSkillMissile);
	BindOne(api.unitDataFlag, sig::UnitDataFlag);
	BindOne(api.clientSkillTargetXY, sig::ClientSkillTargetXY);
	BindOne(api.clientCreateMissile, sig::ClientCreateMissile);
	if (stamp == 0) {
		return false;
	}
	LogEntries(stamp);
	if (policy != nullptr || !build_guard::Matches(stamp)) {
		return false;
	}
	imageBase = exeBase;
	return true;
}

}  // namespace

auto Bind(uint64_t exeBase) noexcept -> bool {
	return BindImage(exeBase, nullptr, sig::Caches);
}

auto Bind(uint64_t exeBase, const build_guard::Policy& policy,
          std::span<const sigscan::Cache> caches) noexcept -> bool {
	return BindImage(exeBase, &policy, caches);
}

auto ImageGuardFailure() noexcept -> const char* {
	return g_imageGuardFailure;
}

auto BoundCoreStamp() noexcept -> std::optional<uint32_t> {
	return g_coreStamp;
}

}  // namespace d2r
