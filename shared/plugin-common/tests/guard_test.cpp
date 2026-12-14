// The image and loader gates on synthetic images and a stand-in loader DLL.
#include "build_guard.h"
#include "d2r.h"
#include "log.h"
#include "parts.h"

#include <cstdio>
#include <cstring>

namespace {

int g_failures = 0;
char coreLog[200];
bool loggedRefusal = false;

void CaptureLog(const D2RL::PluginContext*, const char* line) noexcept {
	if (std::strstr(line, "D2RCore image") != nullptr) {
		std::snprintf(coreLog, sizeof(coreLog), "%s", line);
	}
	loggedRefusal = loggedRefusal || std::strstr(line, "all parts off") != nullptr;
}

void Check(bool ok, const char* what) {
	std::printf("%s: %s\n", ok ? "ok  " : "FAIL", what);
	g_failures += ok ? 0 : 1;
}

// DOS header + 64-bit NT headers with the given TimeDateStamp.
struct FakeImage {
	alignas(16) unsigned char bytes[0x200] = {};
	explicit FakeImage(uint32_t stamp) {
		auto* dos = reinterpret_cast<IMAGE_DOS_HEADER*>(bytes);
		dos->e_magic = IMAGE_DOS_SIGNATURE;
		dos->e_lfanew = 0x80;
		auto* nt = reinterpret_cast<IMAGE_NT_HEADERS64*>(bytes + 0x80);
		nt->Signature = IMAGE_NT_SIGNATURE;
		nt->FileHeader.TimeDateStamp = stamp;
	}
	auto base() const -> uint64_t { return reinterpret_cast<uint64_t>(bytes); }
};

}  // namespace

int main(int argc, char** argv) {
	D2RL::PluginApi api {};
	api.apiSize = sizeof(api);
	api.logInfo = CaptureLog;
	api.logWarn = CaptureLog;
	D2RL::PluginContext context {};
	context.contextSize = sizeof(context);
	context.api = &api;
	plog::Init(&context, "guard-test");

	Check(!build_guard::Matches(0x12345678), "Matches refuses an unknown stamp");
	Check(!build_guard::Matches(0), "Matches refuses stamp 0 (no image)");
	Check(build_guard::Matches(0x6ab3782c), "Matches accepts the 93847 stamp");

	const FakeImage unknown(0x12345678);
	Check(build_guard::ImageStamp(unknown.base()) == 0x12345678, "ImageStamp reads the PE TimeDateStamp");
	Check(!d2r::Bind(unknown.base()), "Bind refuses an image with an unknown stamp");
	Check(d2r::api.getSkillRecord == nullptr && d2r::api.createMissile == nullptr, "nothing is bound after the refusal");
	Check(d2r::imageBase == 0, "imageBase stays 0 after the refusal");

	unsigned char garbage[0x200];
	std::memset(garbage, 0xcc, sizeof(garbage));
	Check(!d2r::Bind(reinterpret_cast<uint64_t>(garbage)), "Bind refuses memory with no PE header");
	Check(!d2r::Bind(0), "Bind refuses a null image base");
	Check(build_guard::ImageStamp(1) == 0, "unreadable memory cannot provide an image stamp");

	const FakeImage expected(0x6ab3782c);
	Check(d2r::Bind(expected.base()), "Bind accepts the 93847 stamp");
	Check(d2r::api.getSkillRecord != nullptr && d2r::imageBase == expected.base(), "Bind binds the table on that image");

	constexpr uint32_t consumerStamp = 0x10203040;
	const FakeImage consumer(consumerStamp);
	const build_guard::Policy gameOnly {consumerStamp};
	Check(!d2r::Bind(0, gameOnly) && d2r::ImageGuardFailure() != nullptr, "configured Bind refuses a zero base");
	Check(!d2r::Bind(expected.base(), gameOnly) && d2r::ImageGuardFailure() != nullptr,
	      "configured Bind refuses the toolkit stamp when the consumer expects another stamp");
	Check(loggedRefusal, "strict refusal logs that every part is off");
	Check(d2r::sig::GetSkillRecord.address == 0 && d2r::api.getSkillRecord == nullptr && d2r::imageBase == 0,
	      "strict refusal clears old entries, pointers and image base");
	Check(!d2r::Bind(consumer.base(), gameOnly) && d2r::ImageGuardFailure() == nullptr &&
	          d2r::BoundCoreStamp() == 0u && d2r::imageBase == 0,
	      "known custom game stamp works without a core list and leaves old fixed RVAs unavailable");

	const uint32_t unknownCore[] = {1, 0};
	const build_guard::Policy badCore {consumerStamp, unknownCore};
	Check(!d2r::Bind(consumer.base(), badCore) && d2r::ImageGuardFailure() != nullptr,
	      "a configured core list refuses a missing module, even if the list contains zero");

	const HMODULE core = argc == 2 ? LoadLibraryA(argv[1]) : nullptr;
	Check(core != nullptr, "load the offline D2RCore fixture");
	const uint32_t coreStamp = build_guard::ImageStamp(reinterpret_cast<uintptr_t>(core));
	Check(coreStamp != 0, "read the loaded fixture's PE stamp");
	const uint32_t supportedCore[] = {coreStamp ^ 1u, coreStamp};
	const build_guard::Policy known {consumerStamp, supportedCore};
	const sigscan::CacheRow rows[] = {{&d2r::sig::RecordOffsets, 0}};
	const sigscan::Cache caches[] = {{consumerStamp, rows, 1, coreStamp}};
	Check(!d2r::Bind(consumer.base(), known, caches) && d2r::ImageGuardFailure() == nullptr &&
	          d2r::BoundCoreStamp() == coreStamp && d2r::imageBase == 0,
	      "known game and core identity unlock signature resolution");
	Check(d2r::sig::RecordOffsets.cached && d2r::sig::RecordOffsets.address == 0,
	      "configured Bind uses the consumer's exact-pair cache and its verified layout marker");
	char expectedLog[100];
	std::snprintf(expectedLog, sizeof(expectedLog), "D2RCore image 0x%08x, loader version offline-guard-test", coreStamp);
	Check(std::strstr(coreLog, expectedLog) != nullptr, "diagnostics log the SDK version beside the core identity");
	const build_guard::Policy otherCore {consumerStamp, std::span(supportedCore, 1)};
	Check(!d2r::Bind(consumer.base(), otherCore) && d2r::ImageGuardFailure() != nullptr &&
	          !d2r::BoundCoreStamp().has_value(),
	      "configured Bind refuses a different nonzero core stamp");

	sigscan::Entry* uses[] = {&d2r::sig::GetSkillRecord};
	parts::Part native {"native", true, nullptr, nullptr, uses};
	parts::Part independent {"independent", false, nullptr};
	char report[parts::ReportSize];
	Check(parts::SkipReason(native, true, "test-plugin", report, sizeof(report)) &&
	          parts::SkipReason(independent, true, "test-plugin", report, sizeof(report)) &&
	          std::strstr(report, "D2RCore image stamp missing or unaccepted") != nullptr,
	      "core refusal takes precedence over every part and reports the reason");
	if (core != nullptr) {
		FreeLibrary(core);
	}
	Check(d2r::Bind(expected.base()) && d2r::ImageGuardFailure() == nullptr &&
	          !d2r::BoundCoreStamp().has_value() && d2r::api.getSkillRecord != nullptr,
	      "legacy binding uses its original stamp and game-only cache after a refusal");

	uint32_t seed[2] = {1, 2};
	Check(d2r::RandomBelow(seed, 0) == 0, "RandomBelow(0) is 0, no division");
	Check(d2r::RandomBelow(seed, 0xffffffffu) < 0xffffffffu && d2r::RandomBelow(seed, 0x80000000u) < 0x80000000u,
	      "RandomBelow keeps n above INT32_MAX");

	std::printf("%d failure(s)\n", g_failures);
	return g_failures == 0 ? 0 : 1;
}
