# missile-sweep: a TEST-ONLY D2RLoader plugin for testing/missile_sweep.py. It never ships: install it only into a
# locked test slot and remove it afterwards. Build with the template's script:
#   powershell -ExecutionPolicy Bypass -File ..\..\..\plugin-template\build.ps1 -Source . -Name missile-sweep [-Sdk <PluginSDK>] [-Tests]
cmake_minimum_required(VERSION 3.29)
project(missile_sweep LANGUAGES CXX RC)

list(APPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/../../../cmake")  # this toolkit
find_package(D2rToolkit REQUIRED)

set(MODKIT_SDK_DIR "" CACHE PATH "D2RLoader PluginSDK directory (empty = <toolkit>/third_party/PluginSDK)")
set(_sdk "${MODKIT_SDK_DIR}")
if(NOT _sdk)
	set(_sdk "${D2R_TOOLKIT_DIR}/third_party/PluginSDK")
endif()
if(NOT EXISTS "${_sdk}/CMakeLists.txt")
	message(FATAL_ERROR "PluginSDK not found at ${_sdk}: init the submodule or pass -DMODKIT_SDK_DIR")
endif()
set(MODKIT_PLUGIN_NAME "missile-sweep" CACHE STRING "Plugin id")
set(MODKIT_PLUGIN_VERSION "0.1.0" CACHE STRING "Plugin version")

set(D2RLPLUGIN_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(BUILD_TESTING OFF CACHE BOOL "" FORCE)
add_subdirectory(${_sdk} PluginSDK EXCLUDE_FROM_ALL)
add_subdirectory(${D2R_TOOLKIT_DIR}/shared/plugin-common plugin-common)
include(ModkitPlugin)
modkit_add_plugin(${MODKIT_PLUGIN_NAME} SOURCES src/plugin.cpp src/plugin.rc)

option(MODKIT_BUILD_TESTS "Build the game-free tests" OFF)
if(MODKIT_BUILD_TESTS)
	enable_testing()
	add_executable(sweep_args_test tests/sweep_args_test.cpp)
	target_include_directories(sweep_args_test PRIVATE src)
	if(MSVC)
		target_compile_options(sweep_args_test PRIVATE /W4 /permissive- /EHsc /utf-8)
		set_property(TARGET sweep_args_test PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded")
	endif()
	add_test(NAME sweep_args_test COMMAND sweep_args_test)
endif()
