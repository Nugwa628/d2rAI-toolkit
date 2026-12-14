#include "ai_registry.h"

#include "log.h"

#include <array>
#include <atomic>
#include <cstring>
#include <utility>

namespace ai_registry {

namespace {

using d2r::At;

struct Row {
	std::atomic<int32_t> row {-1};
	std::atomic<ThinkFn> vanilla {nullptr};
	int32_t classes[MaxClasses] {};
	ThinkFn thinks[MaxClasses] {};
	std::atomic<int> count {0};  // Publishes the initialized class and think entries to Dispatch.

	void Clear() noexcept {
		row.store(-1);
		count.store(0);
		vanilla.store(nullptr);
	}
};
// Registration runs serially at install. A live trampoline can dispatch while another class is added.
Row g_rows[MaxRows];
std::atomic<BeforeThinkFn> g_before {nullptr};
const char* g_refusal = nullptr;  // install is serial: the last Register* call's refusal, null after a success

auto Refuse(const char* reason) noexcept -> bool {
	g_refusal = reason;
	return false;
}

template <int K>
void Trampoline(d2r::Game* game, d2r::Unit* unit, uint8_t* tick) noexcept {
	Dispatch(K, game, unit, tick);
}

template <int... K>
constexpr auto MakeTrampolines(std::integer_sequence<int, K...>) noexcept {
	return std::array<ThinkFn, sizeof...(K)> {&Trampoline<K>...};
}
constexpr auto Trampolines = MakeTrampolines(std::make_integer_sequence<int, MaxRows> {});

auto Slot(uint64_t tableRva, int32_t row) noexcept -> uint64_t {
	return tableRva + static_cast<uint64_t>(row) * d2r::rva::AiRowSize;
}

// What WriteSlot needs: the context to patch through and the image base the expected think rva is added to.
struct Target {
	const D2RL::PluginContext* context;
	uint64_t base;
};

auto WriteSlot(uint64_t slotRva, uint64_t expectedRva, ThinkFn trampoline, void* user) noexcept -> bool {
	const auto* target = static_cast<const Target*>(user);
	if (target->base == 0) {
		return false;  // no image base: write nothing
	}
	const uint64_t vanilla = target->base + expectedRva;
	uint8_t expected[8];
	std::memcpy(expected, &vanilla, sizeof(expected));
	return target->context != nullptr &&
	       target->context->PatchWriteU64(slotRva, expected, sizeof(expected), reinterpret_cast<uint64_t>(trampoline));
}

}  // namespace

void Dispatch(int k, d2r::Game* game, d2r::Unit* unit, uint8_t* tick) noexcept {
	const Row& r = g_rows[k];
	if (unit != nullptr && At<int32_t>(unit, d2r::rva::UnitType) == d2r::rva::UnitMonster) {
		const int32_t classId = At<int32_t>(unit, d2r::rva::UnitClassId);
		const int count = r.count.load();
		for (int i = 0; i < count; ++i) {
			if (r.classes[i] == classId) {
				if (const BeforeThinkFn before = g_before.load(); before != nullptr) {
					before(unit, classId);
				}
				r.thinks[i](game, unit, tick);
				return;
			}
		}
	}
	r.vanilla.load()(game, unit, tick);
}

auto RegisterWithTable(SlotWriter write, void* user, uint64_t tableRva, int32_t monaiRow, uint64_t d2rThink,
                       ThinkFn vanilla, int32_t classId, ThinkFn think) noexcept -> bool {
	if (write == nullptr || vanilla == nullptr || monaiRow < 0 || monaiRow >= d2r::rva::AiRows || think == nullptr) {
		return Refuse(RefusedArgs);
	}
	int k = 0;
	for (; k < MaxRows; ++k) {
		const int32_t row = g_rows[k].row.load();
		if (row == monaiRow || row < 0) {
			break;
		}
	}
	if (k == MaxRows) {
		plog::Warn("ai registry: no free row for monai %d", monaiRow);
		return Refuse(RefusedNoRow);
	}
	Row& r = g_rows[k];
	const int count = r.count.load();
	if (count == MaxClasses) {
		return Refuse(RefusedClasses);
	}
	if (count == 0) {
		r.vanilla.store(vanilla);
		r.row.store(monaiRow);
	}
	r.classes[count] = classId;
	r.thinks[count] = think;
	r.count.store(count + 1);
	// The trampoline can run as soon as the slot changes. A refused write leaves it unpublished.
	if (count == 0 && !write(Slot(tableRva, monaiRow), d2rThink, Trampolines[k], user)) {
		r.Clear();
		plog::Warn("ai registry: monai %d think not swapped (the slot is not D2R's think)", monaiRow);
		return Refuse(RefusedSlot);
	}
	g_refusal = nullptr;
	plog::Info("ai registry: monai %d class %d -> registered think", monaiRow, classId);
	return true;
}

auto RegisterWith(SlotWriter write, void* user, int32_t monaiRow, uint64_t d2rThink, ThinkFn vanilla, int32_t classId,
                  ThinkFn think) noexcept -> bool {
	return RegisterWithTable(write, user, d2r::rva::AiTable, monaiRow, d2rThink, vanilla, classId, think);
}

auto LastRefusal() noexcept -> const char* {
	return g_refusal;
}

void SetBeforeThink(BeforeThinkFn before) noexcept {
	g_before.store(before);
}

auto RegisterAtWith(SlotWriter write, void* user, const sigscan::Entry& table, int32_t monaiRow,
                    uint64_t d2rThinkAddress, int32_t classId, ThinkFn think) noexcept -> bool {
	// The image base comes from the entry (address - rva), not from d2r::imageBase, which is 0 off build 93847
	if (table.state != sigscan::State::Ok || table.address < table.rva) {
		return Refuse(RefusedUnresolved);  // an unresolved entry: touch nothing
	}
	const uint64_t base = table.address - table.rva;
	if (base == 0 || d2rThinkAddress < base) {
		return Refuse(RefusedUnresolved);
	}
	return RegisterWithTable(write, user, table.rva, monaiRow, d2rThinkAddress - base,
	                         reinterpret_cast<ThinkFn>(d2rThinkAddress), classId, think);
}

auto RegisterAt(const D2RL::PluginContext* context, int32_t monaiRow, uint64_t d2rThinkAddress, int32_t classId,
                ThinkFn think) noexcept -> bool {
	const sigscan::Entry& table = d2r::sig::AiTable;
	if (table.state != sigscan::State::Ok || table.address <= table.rva) {
		return Refuse(RefusedUnresolved);  // unresolved, or base 0
	}
	Target target {context, table.address - table.rva};
	return RegisterAtWith(&WriteSlot, &target, table, monaiRow, d2rThinkAddress, classId, think);
}

auto Register(const D2RL::PluginContext* context, int32_t monaiRow, uint64_t d2rThink, int32_t classId,
              ThinkFn think) noexcept -> bool {
	if (d2r::imageBase == 0) {
		return Refuse(RefusedUnresolved);  // Bind() refused the image or has not run: touch nothing
	}
	Target target {context, d2r::imageBase};
	return RegisterWith(&WriteSlot, &target, monaiRow, d2rThink, reinterpret_cast<ThinkFn>(d2r::imageBase + d2rThink),
	                    classId, think);
}

auto Vanilla(int32_t monaiRow) noexcept -> ThinkFn {
	for (const Row& r : g_rows) {
		if (r.row.load() == monaiRow) {
			return r.vanilla.load();
		}
	}
	return nullptr;
}

void ResetForTest() noexcept {
	g_before.store(nullptr);
	g_refusal = nullptr;
	for (Row& r : g_rows) {
		r.Clear();
	}
}

}  // namespace ai_registry
