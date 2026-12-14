// Static registration, stable ordering, and installation through the shared parts table.
#include "part_registry.h"

#include <cstdio>
#include <cstring>

namespace {

int g_failures = 0;
size_t g_statusCount = 0;
char g_status[4][200] {};

void Check(bool ok, const char* what) {
	std::printf("%s: %s\n", ok ? "ok  " : "FAIL", what);
	g_failures += ok ? 0 : 1;
}

int Install(const D2RL::PluginContext*, char* report, size_t size) noexcept {
	std::snprintf(report, size, "sample");
	return 1;
}

int Total() noexcept {
	return 3;
}

void State(const parts::Part& part, char* out, size_t size) noexcept {
	std::snprintf(out, size, "%s (active)", part.report);
}

void First(char*, size_t) noexcept {}
void Second(char*, size_t) noexcept {}
void Third(char*, size_t) noexcept {}

sigscan::Entry g_entry {"entry", "test", sigscan::Kind::Code, 0, 0, "", sigscan::State::Ok};
sigscan::Entry* const g_uses[] = {&g_entry};

const parts::PartReg g_fixed(30, "fixed", true, parts::Reported<Install>);
const parts::PartReg g_plain(10, "plain", false, parts::Reported<Install>);
const parts::PartReg g_constant(20, "constant", parts::Counted<Install, 2>, g_uses, State);
const parts::PartReg g_callable(20, "callable", false, parts::Counted<Install, Total>);

const parts::CountersReg g_third(20, Third);
const parts::CountersReg g_first(10, First);
const parts::CountersReg g_second(20, Second);

}  // namespace

int main() {
	size_t partCount = 0;
	size_t counterCount = 0;
	parts::Part* table = parts::Parts(&partCount);
	const parts::CountersFn* counters = parts::Counters(&counterCount);
	Check(partCount == 4 && std::strcmp(table[0].word, "plain") == 0
	      && std::strcmp(table[1].word, "constant") == 0 && std::strcmp(table[2].word, "callable") == 0
	      && std::strcmp(table[3].word, "fixed") == 0, "parts sort by order and preserve ties");
	Check(counterCount == 3 && counters[0] == First && counters[1] == Third && counters[2] == Second,
	      "counters sort by order and preserve ties");
	Check(!table[0].engine && table[1].engine && !table[2].engine && table[3].engine,
	      "registration preserves engine flags");
	Check(table[1].uses.size() == 1 && table[1].uses[0] == &g_entry && table[1].state == State,
	      "registration preserves signature dependencies and state callback");

	parts::InstallAll(table, partCount, nullptr, "registry-test", false);
	Check(std::strcmp(table[0].report, "sample") == 0, "Reported preserves the install report");
	Check(std::strcmp(table[1].report, "1/2 installed: sample") == 0, "Counted uses a constant total");
	Check(std::strcmp(table[2].report, "1/3 installed: sample") == 0, "Counted uses a callable total");
	Check(std::strncmp(table[3].report, "off: game image differs", 23) == 0,
	      "InstallAll skips a fixed-address part on a different image");
	char line[200];
	Check(parts::SkipReason(table[3], false, "registry-test", line, sizeof(line))
	      && std::strcmp(line, table[3].report) == 0, "SkipReason supplies the skipped part's report");
	parts::Line(table[1], line, sizeof(line));
	Check(std::strcmp(line, "1/2 installed: sample (active)") == 0, "Line uses the registered state callback");

	D2RL::PluginApi api {};
	api.apiSize = D2RL::PluginApiSize;
	api.writeConsoleMessage = [](const D2RL::PluginContext*, const char* message, D2RL::ConsoleMessageKind) noexcept {
		if (g_statusCount < 4) {
			std::snprintf(g_status[g_statusCount], sizeof(g_status[0]), "%s", message);
		}
		++g_statusCount;
	};
	D2RL::PluginContext context {};
	context.contextSize = sizeof(context);
	context.api = &api;
	D2RL::ConsoleCommandContext command {};
	command.plugin = &context;
	parts::WriteStatus(table, partCount, &command);
	Check(g_statusCount == 4 && std::strcmp(g_status[0], "plain sample") == 0
	      && std::strcmp(g_status[1], "constant 1/2 installed: sample (active)") == 0
	      && std::strcmp(g_status[2], "callable 1/3 installed: sample") == 0
	      && std::strncmp(g_status[3], "fixed off: game image differs", 29) == 0,
	      "WriteStatus emits each registered part's status in order");

	for (size_t i = partCount; i < 64; ++i) {
		parts::PartReg(40, "extra", false, nullptr);
	}
	for (size_t i = counterCount; i < 64; ++i) {
		parts::CountersReg(40, First);
	}
	Check(!parts::RegistryOverflowed(), "64 parts and 64 counters fit");
	parts::PartReg(40, "overflow", false, nullptr);
	Check(parts::RegistryOverflowed(), "the 65th part sets the overflow flag");
	parts::CountersReg(40, First);
	parts::Parts(&partCount);
	parts::Counters(&counterCount);
	Check(partCount == 64 && counterCount == 64, "overflow leaves both counts at capacity");

	return g_failures == 0 ? 0 : 1;
}
