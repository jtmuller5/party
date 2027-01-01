cmake_minimum_required(VERSION 3.21)
project(party LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTORCC ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

find_package(Qt6 REQUIRED COMPONENTS Core Gui Network Qml Quick QuickControls2 DBus Test)

# Everything but main.cpp, shared by the app and the tests, so each source
# compiles once and a new file in src/ needs no line here.
file(GLOB party_sources CONFIGURE_DEPENDS src/*.cpp src/*.h)
list(REMOVE_ITEM party_sources ${CMAKE_SOURCE_DIR}/src/main.cpp)
add_library(party_core STATIC ${party_sources})
target_include_directories(party_core PUBLIC src)
target_link_libraries(party_core PUBLIC
  Qt6::Core Qt6::Gui Qt6::Network Qt6::Qml Qt6::Quick Qt6::QuickControls2 Qt6::DBus)
target_compile_options(party_core PUBLIC -Wall -Wextra)

add_executable(party src/main.cpp src/resources.qrc)
target_link_libraries(party PRIVATE party_core)

# The tests load the real Main.qml, so they carry the resources too.
enable_testing()
add_executable(party_tests tests/party_tests.cpp src/resources.qrc)
target_link_libraries(party_tests PRIVATE party_core Qt6::Test)
add_test(NAME party_tests COMMAND party_tests)
set_tests_properties(party_tests PROPERTIES ENVIRONMENT QT_QPA_PLATFORM=offscreen)

# `cmake --install build --prefix ~/.local` puts the app in the launcher
# before it is packaged; a package installs the same files under /usr.
include(GNUInstallDirs)
install(TARGETS party RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
install(FILES share/party.desktop DESTINATION ${CMAKE_INSTALL_DATADIR}/applications)
install(FILES share/party.png DESTINATION ${CMAKE_INSTALL_DATADIR}/icons/hicolor/512x512/apps)
install(FILES LICENSE DESTINATION ${CMAKE_INSTALL_DATADIR}/licenses/party)
