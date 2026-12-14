#include "sweep_args.h"

#include <cstdio>

static int g_fail = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c); ++g_fail; } } while (0)

int main() {
	sweep::Args a;
	CHECK(sweep::Parse("944", &a) && a.row == 944 && a.owner == sweep::Owner::Player && a.skill == 0);
	CHECK(sweep::Parse("  944 monster 512 ", &a) && a.row == 944 && a.owner == sweep::Owner::Monster && a.skill == 512);
	CHECK(sweep::Parse("0 player", &a) && a.row == 0 && a.owner == sweep::Owner::Player);
	CHECK(!sweep::Parse("", &a));
	CHECK(!sweep::Parse(nullptr, &a));
	CHECK(!sweep::Parse("-1", &a));
	CHECK(!sweep::Parse("12 boss", &a));
	CHECK(sweep::Parse("12 player 3 2080", &a) && a.flags == 2080);
	CHECK(sweep::Parse("12", &a) && a.flags == -1);
	CHECK(!sweep::Parse("12 player 3 1 extra", &a));
	CHECK(!sweep::Parse("5 cmonster", &a));
	CHECK(!sweep::Parse("1234567890", &a));
	CHECK(!sweep::Parse("65536", &a));            // would wrap to row 0
	CHECK(sweep::Parse("65535", &a));
	CHECK(!sweep::Parse("1 player 16384", &a));   // skill past 14 bits
	CHECK(!sweep::Parse("12x", &a));

	sweep::Args b;
	b.row = 1124;
	b.owner = sweep::Owner::Monster;
	b.skill = 4095;
	sweep::Args c = sweep::Unpack(sweep::Pack(b));
	CHECK(c.row == 1124 && c.owner == sweep::Owner::Monster && c.skill == 4095 && c.flags == -1);
	b.flags = 0x820;
	b.owner = sweep::Owner::Player;
	c = sweep::Unpack(sweep::Pack(b));
	CHECK(c.flags == 0x820 && c.owner == sweep::Owner::Player && c.skill == 4095);

	const sweep::Path p = sweep::PathFrom(100, 200);
	CHECK(p.x == 105 && p.y == 195 && p.targetX - p.x == -(p.targetY - p.y) && p.targetX > p.x);

	std::printf(g_fail ? "%d failed\n" : "ok\n", g_fail);
	return g_fail ? 1 : 0;
}
