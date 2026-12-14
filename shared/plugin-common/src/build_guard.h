// Checks the running PE images before binding engine addresses. Consumers can pin the game and D2RCore stamps.
#pragma once

#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include "rvas_93847.h"

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <span>

namespace build_guard {

constexpr uint32_t ExpectedImage = d2r::rva::ImageStamp;

struct Policy {
	uint32_t gameStamp = ExpectedImage;
	std::span<const uint32_t> coreStamps {};
};

constexpr auto Matches(uint32_t stamp, const Policy& policy = {}) noexcept -> bool {
	return stamp != 0 && stamp == policy.gameStamp;
}

constexpr auto MatchesCore(uint32_t stamp, const Policy& policy) noexcept -> bool {
	if (policy.coreStamps.empty()) {
		return true;
	}
	for (const uint32_t allowed : policy.coreStamps) {
		if (stamp != 0 && stamp == allowed) {
			return true;
		}
	}
	return false;
}

// TimeDateStamp of a loaded PE image (0 when unavailable).
inline auto ImageStamp(uintptr_t base) noexcept -> uint32_t {
	if (base == 0) {
		return 0;
	}
	const HANDLE process = GetCurrentProcess();
	IMAGE_DOS_HEADER dos {};
	if (!ReadProcessMemory(process, reinterpret_cast<const void*>(base), &dos, sizeof(dos), nullptr) ||
	    dos.e_magic != IMAGE_DOS_SIGNATURE || dos.e_lfanew < static_cast<LONG>(sizeof(dos))) {
		return 0;
	}
	const auto offset = static_cast<uintptr_t>(dos.e_lfanew);
	if (offset > (std::numeric_limits<uintptr_t>::max)() - base) {
		return 0;
	}
	IMAGE_NT_HEADERS64 nt {};
	if (!ReadProcessMemory(process, reinterpret_cast<const void*>(base + offset), &nt,
	                       offsetof(IMAGE_NT_HEADERS64, OptionalHeader), nullptr) ||
	    nt.Signature != IMAGE_NT_SIGNATURE) {
		return 0;
	}
	return nt.FileHeader.TimeDateStamp;
}

inline void Describe(char* out, size_t size, uint32_t stamp, const char* buildVersion,
                     const Policy& policy = {}) noexcept {
	std::snprintf(out, size, "D2R %s, image 0x%08x (expects 0x%08x, %s)", buildVersion != nullptr ? buildVersion : "?",
	              stamp, policy.gameStamp, Matches(stamp, policy) ? "match" : "MISMATCH: engine parts off");
}

}  // namespace build_guard
