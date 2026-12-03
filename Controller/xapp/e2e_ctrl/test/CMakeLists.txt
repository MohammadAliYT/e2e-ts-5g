# Unit tests of the pure decide/ modules: no FlexRIC, no E2, no lab.
# Not part of the FlexRIC build. Build and run from the repository root:
#   cmake -S Controller/xapp/e2e_ctrl/test -B build/e2e_ctrl_test
#   cmake --build build/e2e_ctrl_test
#   ctest --test-dir build/e2e_ctrl_test --output-on-failure
cmake_minimum_required(VERSION 3.16)
project(e2e_ctrl_unit C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(SRC ${CMAKE_CURRENT_SOURCE_DIR}/..)

add_executable(test_decide
  test_decide.c
  ${SRC}/decide/decide_cfg.c
  ${SRC}/decide/policy.c
  ${SRC}/decide/stability.c
  )
target_include_directories(test_decide PRIVATE ${SRC})
# config.h needs the E2AP version of the FlexRIC build (only for its #error check)
target_compile_definitions(test_decide PRIVATE E2AP_V2)
target_compile_options(test_decide PRIVATE -W -Wall -Wextra -Werror)
target_link_libraries(test_decide PRIVATE m)

enable_testing()
add_test(NAME decide COMMAND test_decide)
