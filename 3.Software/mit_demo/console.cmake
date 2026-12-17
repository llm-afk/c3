function(configure_console_wave)
    target_compile_definitions(wave_view PRIVATE WAVE_AUTO_Y_FILL=0.70 WAVE_AUTO_Y_DELAY_MS=80)
    set_target_properties(wave_native PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}"
        RUNTIME_OUTPUT_DIRECTORY_RELEASE "${CMAKE_BINARY_DIR}"
        ARCHIVE_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")
endfunction()
cmake_language(DEFER CALL configure_console_wave)
