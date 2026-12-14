// A stand-in for the already loaded core module, never linked to the plugin library.
extern "C" __declspec(dllexport) auto __cdecl Version() noexcept -> const char* {
	return "offline-guard-test";
}
