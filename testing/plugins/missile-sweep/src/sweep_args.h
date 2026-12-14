// `msweep <missile row> [player|monster] [skill id]`: the console command's arguments. Pure, tested without a game.
#pragma once

#include <cstdint>
#include <cstdlib>
#include <cstring>

namespace sweep {

enum class Owner : uint8_t { Player, Monster };
constexpr const char* OwnerNames[] = {"player", "monster"};

struct Args {
	int32_t row = -1;
	Owner owner = Owner::Player;
	int32_t skill = 0;  // params.skill: the skill that fires the missile in play (0 = Attack), so skill-filtered HD layers apply
	int32_t flags = -1;  // MissileParams::flags override (-1: the default); calibration only
};

inline auto ParseInt(const char* s, size_t n, int32_t* out) noexcept -> bool {
	if (n == 0 || n > 9) {
		return false;
	}
	int32_t v = 0;
	for (size_t i = 0; i < n; ++i) {
		if (s[i] < '0' || s[i] > '9') {
			return false;
		}
		v = v * 10 + (s[i] - '0');
	}
	*out = v;
	return true;
}

// false on anything but "<row> [player|monster] [skill] [flags]"; `args` may be null (no arguments)
inline auto Parse(const char* args, Args* out) noexcept -> bool {
	*out = Args {};
	const char* p = args != nullptr ? args : "";
	int field = 0;
	while (*p != '\0') {
		while (*p == ' ' || *p == '\t') {
			++p;
		}
		if (*p == '\0') {
			break;
		}
		const char* start = p;
		while (*p != '\0' && *p != ' ' && *p != '\t') {
			++p;
		}
		const size_t n = static_cast<size_t>(p - start);
		if (field == 0) {
			if (!ParseInt(start, n, &out->row)) {
				return false;
			}
		} else if (field == 1) {
			bool found = false;
			for (uint8_t i = 0; i < 2; ++i) {
				if (n == std::strlen(OwnerNames[i]) && std::strncmp(start, OwnerNames[i], n) == 0) {
					out->owner = static_cast<Owner>(i);
					found = true;
				}
			}
			if (!found) {
				return false;
			}
		} else if (field == 2) {
			if (!ParseInt(start, n, &out->skill)) {
				return false;
			}
		} else if (field == 3) {
			if (!ParseInt(start, n, &out->flags)) {
				return false;
			}
		} else {
			return false;
		}
		++field;
	}
	// Pack keeps 16 bits of row and 14 of skill: refuse what would wrap to another row or skill
	return field >= 1 && out->row <= 0xffff && out->skill <= 0x3fff;
}

// Userdata for the game-thread job: row (bits 0-15), owner (16), skill (18-31), flags + 1 (32-63)
inline auto Pack(const Args& a) noexcept -> uintptr_t {
	return static_cast<uintptr_t>((static_cast<uint64_t>(a.row) & 0xffff) |
	                              (static_cast<uint64_t>(a.owner) << 16) |
	                              ((static_cast<uint64_t>(a.skill) & 0x3fff) << 18) |
	                              (static_cast<uint64_t>(static_cast<uint32_t>(a.flags + 1)) << 32));
}
inline auto Unpack(uintptr_t v) noexcept -> Args {
	Args a;
	a.row = static_cast<int32_t>(v & 0xffff);
	a.owner = static_cast<Owner>((v >> 16) & 1);
	a.skill = static_cast<int32_t>((v >> 18) & 0x3fff);
	a.flags = static_cast<int32_t>(static_cast<uint32_t>(static_cast<uint64_t>(v) >> 32)) - 1;
	return a;
}

// Where the missile starts and aims, from the player's subtile position: 5 subtiles screen-right of the player (+x -y
// is screen-right in D2's isometric view), clear of the player's own animation, flying further right.
struct Path {
	int32_t x, y, targetX, targetY;
};
inline auto PathFrom(int32_t px, int32_t py) noexcept -> Path {
	return {px + 5, py - 5, px + 35, py - 35};
}

}  // namespace sweep
