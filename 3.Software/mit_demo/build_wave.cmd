@echo off
cd /d "%~dp0"
if not defined C3_WAVE_DIR set "C3_WAVE_DIR=%~dp0..\..\..\wave"
cmake -S "%C3_WAVE_DIR%" -B build -G "MinGW Makefiles" -DCMAKE_PROJECT_INCLUDE="%~dp0console.cmake" -DCMAKE_BUILD_TYPE=Release "-DCMAKE_CXX_FLAGS_RELEASE=-O2 -DNDEBUG" -DCMAKE_SHARED_LINKER_FLAGS=-static -DWAVE_BUILD_HOST_DEMOS=OFF -DWAVE_BUILD_DEMO=OFF || exit /b 1
cmake --build build --target wave_native -j 6
