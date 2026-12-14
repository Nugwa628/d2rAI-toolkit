// Fail closed: with the image base at 0 (the guard refused, or Bind() never ran) no shared helper computes or calls an
// engine address and no thunk slot is written.
#include "ai_registry.h"
#include "d2r.h"
#include "sig.h"

#include <cstdio>

namespace {

int g_failures = 0;

void Check(bool ok, const char* what) {
	std::printf("%s: %s\n", ok ? "ok  " : "FAIL", what);
	g_failures += ok ? 0 : 1;
}

int g_writes = 0;
auto CountWrite(uint64_t, uint64_t, ai_registry::ThinkFn, void*) noexcept -> bool {
	++g_writes;
	return true;
}
void Think(d2r::Game*, d2r::Unit*, uint8_t*) noexcept {}

}  // namespace

int main() {
	using Fn = void (*)() noexcept;
	d2r::imageBase = 0;
	Check(d2r::Engine<Fn>(d2r::rva::AiTable) == nullptr, "Engine(rva) is null at base 0");
	Check(d2r::Engine<Fn>(0) == nullptr, "Engine(0) is null at base 0");

	sigscan::Entry unresolved {"X", "test", sigscan::Kind::Rip, 0, 0, ""};
	unresolved.address = 0x1234;  // a stale address on an entry that did not resolve
	Check(d2r::Engine<Fn>(unresolved) == nullptr, "Engine(entry) is null for an unresolved entry");

	Check(!ai_registry::Register(nullptr, 3, 0x5b1ca0, 5, &Think), "Register refuses at base 0");

	// An entry whose address equals its rva means base 0: refused, nothing written (RegisterAt and RegisterAtWith)
	sigscan::Entry table {"AiTable", "test", sigscan::Kind::Rip, 0, 0, ""};
	table.state = sigscan::State::Ok;
	table.rva = 0x2000;
	table.address = 0x2000;
	ai_registry::ResetForTest();
	Check(!ai_registry::RegisterAtWith(&CountWrite, nullptr, table, 3, 0x5b1ca0, 5, &Think) && g_writes == 0,
	      "RegisterAtWith refuses at base 0 and writes nothing");

	Check(sigscan::ScanUnique(0, "90", 0, nullptr) == -1, "ScanUnique (HookBySignature) finds nothing at base 0");

	std::printf("%d failure(s)\n", g_failures);
	return g_failures == 0 ? 0 : 1;
}
